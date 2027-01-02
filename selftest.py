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
    import event_pigs
    text = {p: open(p, encoding="utf-8").read() for p in E.pages()}
    pigs = {p: {x["no"]: x for x in json.loads(re.search(r"^const D=(\{.*\});$", t, re.M).group(1))["p"]} for p, t in text.items()}
    a = next(iter(pigs.values()))
    for p, x in pigs.items():
        diff = [n for n in a.keys() | x.keys() if a.get(n) != x.get(n)]
        assert not diff, f"{os.path.basename(p)} 和首頁不一樣的編號:{diff}"
    e = {"game": {"name": "測試豬", "rare": 5, "foods": ["雜糧", "玉米"], "graze": True, "hours": 12.5}, "color": "米色"}
    more = dict(gap=1, medal=[123.9, 165.3], low=2000, hint="有點挑食", since="2026-12")
    full = dict(pNo=1998, name="全資料豬", rare=3, color="灰色", foods_zh=["紅薯"], eat_times=2, isExer=0, lifespan=10.0, price=3000, place=[98], source="table", more=more)
    keep = event_pigs.rows
    event_pigs.rows = lambda: keep() + [full]
    try:
        for t in text.values():
            t2 = E.put_pig(t, 1999, e)
            assert t2.count('"no":1999}') == 1 and E.put_pig(t2, 1999, e) == t2
            t3 = E.put_pig(t2, 1998, {})
            row = lambda name: (E.table(t3, name) or [{}])[0]
            p = next(p for p in row("D")["p"] if p["no"] == 1998)
            assert p == {"n": "全資料豬", "s": 3, "t": 10, "f": "紅薯", "g": False, "c": 2, "w": "", "col": "灰", "no": 1998}, p
            assert (row("PR")["1998"], row("XT")["1998"], row("LOW")["1998"]) == (3000, [1, 123.9, 165.3], 2000)
            assert 1998 in row("TIP")["有點挑食"] and row("DEB")["2026-12"] == [1998]
            if "const DATA=" in t:
                assert row("DATA")[-2:] == [[1999, "測試豬", 5, 1, [0, 0, 0], {}, [99]], [1998, "全資料豬", 3, 1, [0, 0, 0], {}, [98]]]
            else:
                assert row("ACQ")["1998"] == {"h": {"98": 0}}
            t4 = E.put_pig(t, 400, {"game": e["game"], "color": "白色"})          # 網站只有名字的舊活動豬:用網站的寫法(名字是收集紀錄的鍵)
            assert '{"n":"埃及豬后","s":5,"t":12.5,' in t4 and "測試豬" not in t4
            assert E.put_pig(t, 1186, {}) == t, "網站本來就有整列的不動"
    finally:
        event_pigs.rows = keep
    return f"{len(text)} 頁、{len(a)} 隻;新豬每張表都寫、寫兩次不變"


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
            case("等使用者更新遊戲 → 只記一行", [dict(res("QUICK"), mode="WAIT", log="2026-12-29 12:38 (自動)等使用者更新遊戲,這輪沒巡")], mode="WAIT")
            H.start = keep[3]                                                                         # 真的 start():不碰畫面、不跑 routine
            game_guard.ensure = lambda m: dict(msgs=[], done=None, fail=None, wait="等使用者更新遊戲(12-29 11:52 起)")
            H.run_routine, run = None, H.run_routine
            r = H.start(False, auto=True)
            H.run_routine = run
            assert r["mode"] == "WAIT" and r["need_ai"] == [] and r["log"].endswith("這輪沒巡"), r
        finally:
            H.HERE, H.subprocess, H.check_other, H.start, H.run_py, game_guard.ensure, soft_retry.PATH = keep[:-1]
            os.chdir(keep[-1])
    return f"{cases} 種情況"


def t_notify():
    import notify as N, wake_ai as W
    keep = (N.attempt, N.post, N.LOG, N.PEND, N.WAIT)
    with tempfile.TemporaryDirectory() as d:
        try:
            N.LOG, N.PEND, N.WAIT = os.path.join(d, "n.log"), os.path.join(d, "p.json"), (0,) * N.TRIES
            tries = []
            N.attempt = lambda t, h: (tries.append(t), (False, "測試"))[1]
            assert N.run("一般", "x") == 1 and len(tries) == N.TRIES and len(N.pending()) == 1
            N.run("拍賣", "x", time.time() + 100)
            assert len(N.pending()) == 1                    # 有期限的不補發
            tries.clear()
            N.run("過期", "x", time.time() - 1)
            assert len(tries) == 1
            N.attempt = lambda t, h: (tries.append(h), (True, "好"))[1]
            assert N.run("下一則", "y") == 0 and "一般" in tries[-1] and not N.pending()          # 送成就補發之前的
            N.attempt, sent = keep[0], []
            N.post = lambda text, mode: (sent.append((text, mode)), (mode is None, 200 if mode is None else 400, "測試"))[1]
            assert N.attempt("a<b", "x")[0] and [m for _, m in sent] == ["HTML", None] and "a<b" in sent[1][0]       # 格式不對 → 純文字
            sent.clear()
            assert N.attempt("t", "<b>長</b>" * 3000)[0] and sent[0][1] is None and len(sent[0][0]) <= 4096
        finally:
            N.attempt, N.post, N.LOG, N.PEND, N.WAIT = keep
    assert N.to_text("<b>一</b><br>A &amp; B<ul><li>5<6</li><li><u>二</u></li></ul><i>完</i>") == "<b>一</b>\nA &amp; B\n• 5&lt;6\n• 二\n\n<i>完</i>"
    c = W.cfg(True)
    assert W.notice(c, "壞了", 0, "紀錄\n<<<通知\n✅ 賺錢號|好了\n<b>內文</b>\n通知>>>\n") == ("✅ 賺錢號|好了", "<b>內文</b>")
    assert "壞了" in W.notice(c, "壞了", 0, "忘了寫")[1] and "weekly limit" in W.notice(c, "壞了", 1, "You've hit your weekly limit")[1]
    return "重試、補發、過期、格式、AI 沒跑成也通知"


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
    return "模擬器沒開才開;" + store_wait() + ";" + fresh_event()


def fresh_event():
    """期間限定狩獵場開了、地圖上卻沒有:開場前打開的遊戲才重開,而且只在能重開的時候。"""
    import datetime as dt
    import game_guard as G
    keep = {k: getattr(G, k) for k in ("_c", "uptime", "conf", "recent", "outdated", "version", "reopen")}
    try:
        now = dict(dev=G.DEVICES["money"], up=7200, auto=True, n=0, old=None)
        G._c, G.uptime, G.version = lambda: types.SimpleNamespace(DEVICE=now["dev"]), lambda: now["up"], lambda: 208
        G.conf, G.recent, G.outdated = lambda: {**G.DEFAULT, "auto": now["auto"]}, lambda who: now["n"], lambda code: now["old"]
        G.reopen = lambda money, stop: (True, "回到小屋", ["視窗"]) if money and stop else 1 / 0
        ask = lambda **k: (now.update(k), G.refresh(True, dt.datetime.now() - dt.timedelta(hours=1)))[1]
        assert ask() == (True, "回到小屋") and ask(up=1800) is None and ask(up=None) is None
        for bad in (dict(dev=G.DEVICES["blue"]), dict(auto=False), dict(n=G.MAX_PER_DAY), dict(old="12-31 12:30")):
            kept = dict(now, up=7200)
            assert ask(up=7200, **bad) is None, bad
            now.update(kept)
        assert ask(up=7200) == (True, "回到小屋")
    finally:
        for k, v in keep.items():
            setattr(G, k, v)
    return "新場地沒出現會重開一次"


def store_wait():
    """遊戲強制更新(2026-12-29):只通知一次、之後安靜等、另一台不重開、使用者在商店裡不打擾、更新好自己接手。"""
    import clean as C, game_guard as G, health
    keep = {k: getattr(G, k) for k in ("STATE", "vm", "conf", "_c", "uptime", "in_front", "version", "reopen")}
    pen, store, other = "小屋", "更新", "商店 App"
    now = dict(img=store, up=600.0, front=True, code=207)
    opened = []
    with tempfile.TemporaryDirectory() as d:
        try:
            G.STATE = os.path.join(d, "s.json")
            json.dump({"money": [1]}, open(G.STATE, "w"))
            G.vm, G.conf = (lambda w, *c: {"is_process_started": True}), (lambda: {**G.DEFAULT, "auto": True})
            G._c = lambda: types.SimpleNamespace(DEVICE=now["dev"], screen=lambda: now["img"], store_update=lambda i: i == store, pen_tab=lambda i: i == pen,
                                                 popup=lambda i: None, update_yes=lambda i: None)
            G.uptime, G.in_front, G.version = (lambda: now["up"]), (lambda: now["front"]), (lambda: now["code"])
            title, G.on_title = G.on_title, lambda i: False

            def reopen(money, stop):
                opened.append((money, stop))
                return (False, G.STORE, []) if now["code"] == 207 else (True, "回到小屋", [])
            G.reopen = reopen

            def go(who, **k):
                now.update(k, dev=G.DEVICES[who])
                r = G.ensure(who == "money")
                return "wait" if r.get("wait") else "fail" if r["fail"] else r["done"] or "ok"
            assert not health.game(None)[0]
            assert go("blue", up=49 * 3600, img=pen) == "fail" and opened == [(False, True)]       # 重開後停在更新畫面 → 通知
            assert go("blue", up=600, img=store) == "wait" and go("blue", front=False, img=other) == "wait" and len(opened) == 1      # 不再叫醒;使用者在商店裡也不搶
            assert go("money", up=49 * 3600, img=pen, front=True) == "ok" and len(opened) == 1     # 另一台:滿 48 小時也先不重開
            assert G.store_pending("blue") and not G.store_pending("money") and len(health.game(None)[0]) == 2
            assert go("money", up=None, img=None, front=False) == "fail" and go("money") == "wait"  # 它自己當掉 → 也只通知一次
            assert go("blue", code=208, up=None, img=None, front=False).startswith("重開遊戲") and not G.store_pending("blue")          # 更新好了 → 自己開回來
            assert go("blue", up=600, img=pen, front=True) == "ok" and len(health.game(None)[0]) == 2
            assert go("money", code=208, up=60, img=pen, front=True) == "ok" and not health.game(None)[0]
            assert G.outdated(207) is None and go("money", up=49 * 3600) .startswith("重開遊戲")
        finally:
            for k, v in keep.items():
                setattr(G, k, v)
            G.on_title = title
    seen = [f for f in ("tab_pen.png", "btn_no.png", "update_ask.png") if C.store_update(np_pad(C.imread(os.path.join(C.TPL, f))))]
    assert not seen and C.store_update(np_pad(C.imread(os.path.join(C.TPL, "store_update.png"))))
    if C.TPL_X is None:
        C.TPL_X = C.imread(os.path.join(C.TPL, "btn_x.png"))
    assert C.popup(np_pad(C.imread(os.path.join(C.TPL, "data_changed.png"))))[0] == "data"      # 有更新數據 → OK
    return "強制更新只通知一次、更新好自己接手"


def np_pad(img):
    """把樣板放進一張 900x1600 的空白畫面中間。"""
    import numpy as np
    out = np.full((1600, 900, 3), 200, np.uint8)
    h, w = min(img.shape[0], 440), min(img.shape[1], 390)
    out[565:565 + h, 255:255 + w] = img[:h, :w]
    return out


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
        ev["candidates"][0]["value"] = 2                                            # 一半沒收過 → 寫機率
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

        # 期間限定場(2027-01-02):草地不能當成樹葉;繩圈中心不落在樹上(旁邊還有時機就不丟);落空後等計時器跳回去才丟下一繩
        import cv2
        import hunt as HU
        fld = np.full((1600, 900, 3), (153, 217, 194), np.uint8)
        fld[700:900] = (138, 209, 184)                                                  # 草地的深色花紋
        assert HU.find_trees(fld).mask is None
        cv2.ellipse(fld, (700, 800), (150, 180), 0, 0, 360, (79, 156, 115), -1)
        tm = MH.tree_mask(fld).mask
        assert HU.leaf_near((700, 800), tm, 10, 10) and not HU.leaf_near((300, 800), tm, 150, 70), "樹葉還是要認得"
        A.TRY, A.LAST, tree.mask = H.ColorAim.TRY, H.ColorAim.LAST, np.zeros((750, 900), bool)
        tree.mask[200:500, 400:650] = True
        A.orig, A.gain = (MH.choose, MH.LEVELS), {"肉色": 1.0, "白色": .5}
        try:
            low = lambda x, y, v=20.0: dict(st(x, v), cy=np.array([0., (1600 - y) / MH.S]))
            assert who(2.0, low(180, 900), low(60, 900)) == 1, "最想要的在樹後面 → 丟另一隻"
            assert who(2.0, low(180, 900), low(185, 900)) == 0, "都在樹後面才硬丟"
        finally:
            MH.LEVELS = A.orig[1]
        def wait(*seq):
            """seq = 一張張畫面上的計時器;None = 已經不是狩獵畫面 → (結果, 看了幾張)。"""
            s, n, keep2 = list(seq), [0], (H.screen, H.time)
            H.screen = lambda: n.__setitem__(0, n[0] + 1) or s[min(n[0], len(s)) - 1]
            H.time = types.SimpleNamespace(time=lambda: n[0] * .3, sleep=lambda x: None)
            try:
                return H.after_throw(types.SimpleNamespace(vis=types.SimpleNamespace(in_game=lambda i: i is not None, timer=lambda i: i))), n[0]
            finally:
                H.screen, H.time = keep2
        assert wait(2.0, 2.0, 1.9, 9.9, 9.6) == (True, 4) and wait(2.0, 2.0, None) == (False, 3) and wait(9.5, 9.3, 9.1) == (True, 3) and wait(2.0)[0]

        # 成功視窗的「當月限定」標籤從大縮小,會蓋住星星 → 不動了才讀(2027-01-02 ★3 讀成 2 顆);一直在動 → 最多等 4 秒
        keep2, blank = (H.screen, H.time), np.zeros((1600, 900, 3), np.uint8)
        def pop(*sizes):
            n, pics = [0], []
            for w in sizes:
                pics.append(blank.copy())
                pics[-1][500:500 + w, 760 - w:760] = 200
            H.screen = lambda: n.__setitem__(0, n[0] + 1) or pics[min(n[0], len(pics) - 1)]
            H.time = types.SimpleNamespace(time=lambda: n[0] * .5, sleep=lambda x: None)
            try:
                return int((H.settled(pics[0])[500] > 0).any(axis=1).sum()), n[0]
            finally:
                H.screen, H.time = keep2
        assert pop(400, 250, 120, 140, 140, 9) == (140, 4) and pop(90) == (90, 1) and pop(*range(400, 20, -20))[1] == 8, pop(400, 250, 120, 140, 140, 9)

        # 整場:pens 小屋 → 選券 → 道具 → 場地 → 成功畫面
        def game(pl, catches, tickets=1, known=1, apple="", field=("肉色",) * 5, won="狩獵成功 體重 筆記"):
            """catches = 每一繩抓到的 (顏色, 星, 性別);None = 沒套到。→ (代碼, 紀錄那行, 做了哪些事, 存了什麼)"""
            g, did, saved, clk, waits = dict(page="pen", rope=0, n=tickets), [], {}, [1e6], []

            class Aim:
                vis = types.SimpleNamespace(in_game=lambda i: i == "field", timer=lambda i: waits.append(i) or (2.0 if len(waits) % 4 else 9.8))
                stream, colors, gain = True, list(field), {}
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
            text = dict(pen="飼養頭數 6/7 放牧場", items="使用道具", won=won, map="小豬狩獵 NORMAL SPECIAL", dialog="一次會消費", field="")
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
        re_ = dict(plan(pig(1, "肉色", 2) | dict(net=3000), pig(2, "白色", 3, 2) | dict(net=1000)), event=True, year=2026, have=[1])      # 期間限定、券夠:收過的每一繩都放生,這場沒留下 → 巡場接著再打
        code, line, _, saved = game(dict(re_, reroll=True), [("肉色", 2, "♂")] * 3)
        assert code == 0 and "留 #" not in line and line.count("肉色★2不挑食") == 3 and "丟 3 繩" in line and not saved.get("kept"), line
        assert "留 #" in game(re_, [("肉色", 2, "♂")] * 3)[1] and "留 #" in game(dict(re_, reroll=True), [("肉色", 2, "♂"), ("白色", 3, "♂")], field=["肉色", "白色"])[1]
        ev = dict(plan(pig(1, "肉色", 2) | dict(net=3000), pig(2, "肉色", 3, 2) | dict(net=1000)), event=True, year=None, have=[1])      # 活動狩獵:★2 收過、★3 沒收過
        two = [("肉色", 2, "♀"), ("肉色", 3, "♀")]
        assert "放生 肉色★2不挑食;丟 2 繩" in game(ev, two)[1]
        assert "丟 1 繩" in game(ev, two, won="狩獵成功 體重 筆記 當月限定豬種獲得!!")[1], "有當月限定標章、又對不上已知的月限定豬 → 新豬,一定留"
        assert "丟 2 繩" in game(dict(ev, year=2026), two, won="狩獵成功 體重 筆記 當月限定豬種獲得!!")[1], "期間限定狩獵場每種都是月限定,不看標章"
        assert "(沒收過的活動豬)" in game(dict(ev, have=[]), two)[1]
    finally:
        P.weight = keep
        P._ODDS.clear()
    img = np.zeros((1600, 900, 3), np.uint8)
    img[460:520, 150:230] = (180, 100, 0)
    assert H.pig_sex(img) == "♂"
    img[460:520, 150:230] = (60, 40, 230)
    assert H.pig_sex(img) == "♀" and H.pig_sex(img * 0) is None
    return "瞄準、留不留、整場流程 12 種"


def t_event():
    """活動狩獵(2026-12-29):期間限定狩獵場開始前券留著、開著的兩天排第一;沒收過的先抓;當月限定標章、對不上的新豬都要留。"""
    import datetime as dt
    import numpy as np
    import clean as C
    import event_board as B
    import event_new as E
    import event_pigs as V
    import hourly as H
    import hunt_daily as HD
    import hunt_plan as P
    import stock_plan
    import strategy
    import weekly_goal as W
    argv, sys.argv = sys.argv, ["hunt_auto.py", "blue", "日本", "普通", "--buy-normal"]      # 和 t_hunt 一樣(只會載入一次)
    try:
        import hunt_auto as A
    finally:
        sys.argv = argv
        os.environ["MUMU_DEV"] = "127.0.0.1:1"
    now, day = dt.datetime(2026, 12, 29, 18, 5), dt.date(2026, 12, 29)
    show = H.hunt_plan_lines(dict(why="期間限定狩獵(只開到 01-03 12:00,不限張數):EVENT 券 9 張,先抓沒收過的", p=0, plan={}))
    assert show[0].strip("─ ") == "狩獵:期間限定狩獵(只開到 01-03 12:00,不限張數)" and show[1:3] == ["  ・EVENT 券 9 張", "  ・先抓沒收過的"], show

    # 看板預告(兩次真的辨識結果;年份都讀壞了)
    tail = "可以抓到2026年月限定豬的期間限定狩獵場出現囉!|去年沒有GE刂的場主"
    want = [{"from": "2027-01-01 12:00", "to": "2027-01-03 12:00", "year": 2026}]
    for t in ("12/29(12:00)~12/3102:00)|現在只要在活動期間出貨就會特別贈送2張!|一下次活動預告|2026年狩獵|【,活動期間】|202刃1/1(12:00)~1/3(12:00)|" + tail,
              "12/29《12:00)~12/31《12:00)|只要在活動期間出貨|2026年狩獵|活動期間】|20/1/1(12:00)~1/3(12:00)|" + tail, "【活動期間】2027/1/1(12:00)～1/3(12:00)|" + tail):
        assert B.hunts(t, now) == want == B.hunts(t, dt.datetime(2027, 1, 2)) and B.hunts(t, dt.datetime(2027, 1, 3, 12, 1)) == [], t
    s, twin = {"hunts": [{"from": "2026-12-01 12:00", "to": "2026-12-03 12:00", "year": 2025}]}, dict(want[0], to="2027-01-03 11:00")
    assert B.note_hunts(s, want, now) == want and B.note_hunts(s, [twin], now) == [] and s["hunts"] == want, "過期的丟掉、同一場不記兩次"
    assert B.hunts("活動期間|1/1(12:00)~1/3(12:00)|出貨活動", now) == [] == B.hunts("活動日期12/18(12:00)~12/24(12:00)|領取時間12/24(12:00)~12/27(23:59)|限定豬", now)

    # 候選:清單上的月份照年份分,別年的不混進來
    keep = (B.STATE, E.SHIPPED, E.WEB, E.STATE, HD.HERE)
    with tempfile.TemporaryDirectory() as d:
        put = lambda name, x: json.dump(x, open(os.path.join(d, name), "w", encoding="utf-8"), ensure_ascii=False)
        try:
            B.STATE, E.SHIPPED, E.WEB, E.STATE, HD.HERE = (os.path.join(d, x) for x in ("board.json", "shipped.json", "web.json", "new.json", ""))
            row = lambda n, color, place: dict(pNo=n, name=f"新{n}", rare=3, eatable="", eat_times=1, eat_max=None, eatable_time=1, isExer=0, lifespan=8.0, price=3000,
                                               color=color, event=True, foods_zh=[], place=place, source="table")
            put("web.json", [row(1224, "灰色", [81]), row(1225, "米色", [98]), row(1221, "灰色", []) | dict(rare=4)])
            put("new.json", {"1224": {"first": "2027-01-05 00:00"}, "1226": {"first": "2027-01-01 15:00"}})
            put("shipped.json", {"blue": [1186, 1221]})
            V._cache.pop("rows", None)
            nos = lambda *a: {r["pNo"] for r, _, _ in V.pool(*a)}
            dec, jan, all26 = nos(day), nos(dt.date(2027, 1, 5)), nos(None, 2026)
            assert {1221, 0, 1225, 1186} <= dec and not {1177, 1203, 1224} & dec, dec
            assert {1224, 1225} <= jan and not {1182, 1221, 0} & jan, jan
            assert {1182, 1219, 1221, 0} <= all26 and not {1177, 1186, 1224} & all26 and len(all26) == 24, all26

            # 去年 12 月的月限定豬,今年 1 月的期間限定狩獵場才第一次抓到 → 還是去年的,取代「還沒有編號」的那一隻(2027-01-01)
            web = json.load(open(E.WEB, encoding="utf-8"))
            put("web.json", web + [row(1226, "白色", [92]) | dict(isExer=1)])
            V._cache.pop("rows", None)
            assert nos(None, 2026) == all26 - {0} | {1226} and 1226 not in nos(dt.date(2027, 1, 5)) | nos(dt.date(2027, 12, 5)), nos(None, 2026)
            owl = V.plan("money", [1203], 2026, day)
            assert P.judge(owl, "白色", 3, "不挑食", True, "♂", [], 0)[:2] == (True, .5), "收過翠鳥豬,長得一樣的白貓頭鷹豬還是沒收過的"
            put("web.json", web)
            V._cache.pop("rows", None)

            # 留不留:沒收過的 > 收過的;標章把當月限定分開;對不上的 = 新豬
            p = V.plan("blue", [1187], now=day)
            val = {c["pNo"]: c["value"] for c in p["candidates"]}
            assert (val[1186], val[1187], val[1194], val[0]) == (0, 0, 2, 2), val
            says = lambda color, rare, picky, exer, badge, rest=("肉色",) * 4, left=2, pl=p: P.judge(pl, color, rare, picky, exer, "♀", list(rest), left, badge)
            assert says("白色", 3, "不挑食", True, True)[:2] == (True, 1.0) and says("肉色", 3, "不挑食", False, False, ["粉紅色"] * 4)[:2] == (True, 1.0)
            assert says("灰色", 4, "不挑食", False, True)[:2] == (False, 0.0) and says("粉紅色", 4, "不挑食", False, False)[0] is False      # 收過的:地獄三頭豬、紅茶豬
            assert says("粉紅色", 4, "不挑食", False, False, left=0)[0] and says("粉紅色", 4, "不挑食", False, True)[:2] == (True, 1.0)        # 有標章的粉紅色:沒資料的新豬
            assert says("白色", 2, "不挑食", None, True)[2] == says("白色", 3, "不挑食", None, True)[2] != [] and says("白色", 2, "不挑食", None, True)[2][0]["name"] != V.UNKNOWN["name"], "放牧讀不到 = 被標籤蓋住,星星也可能少數"
            assert says("米色", 5, "挑食", True, False)[2][0]["name"] == V.UNKNOWN["name"] and says("米色", 5, "挑食", True, False)[0]
            assert [c for c, _ in P.odds(p).order(["粉紅色", "白色", "灰色"], 1)] == ["白色", "粉紅色", "灰色"] and "沒收過" in P.keep_rule(p) and "% 沒收過" in "".join(P.keep_lines(p))
            y = V.plan("blue", [], 2026)
            assert (y["field"], y["ticket_btn"], len(y["candidates"])) == ("期間限定狩獵", "EVENT", 24) and says("灰色", 4, "不挑食", False, None, pl=y)[1] == .667      # 三種長一樣,一種收過

            # 期間限定:都沒收過時先抓長得快的;快關了就不分;沒收過的還是比收過的先;對不上的新豬一定留(2027-01-01)
            by = lambda left, own=(): {c["pNo"]: P.worth(c) for c in V.plan("money", own, 2026, day, left)["candidates"]}
            w = by(40)
            assert w[1189] > w[1196] > w[1192] > w[1219] > w[1204] and min(w.values()) > 200, w                    # 6、8、12、18、24 小時
            assert by(40, [1189])[1189] < min(v for n, v in by(40, [1189]).items() if n not in (1189, 1221)) and by(40, [1189])[1189] > 0
            w = by(2)
            assert max(w.values()) - min(w.values()) < 3, "快關了 → 每種都佔到關門為止,只差淨利"
            fast = V.plan("money", [], 2026, day, 40)
            assert P.judge(fast, "米色", 5, "挑食", True, "♂", ["灰色"] * 4, 2)[0] and P.judge(fast, "白色", 3, "挑食", False, "♂", ["灰色"] * 4, 2)[0]
            assert P.judge(fast, "灰色", 4, "不挑食", True, "♂", ["白色"] * 4, 2)[0] is False and P.judge(fast, "灰色", 4, "不挑食", True, "♂", [], 0)[0], "24 小時的第一繩先放,最後一繩還是留"
            assert "slot" not in y["candidates"][0] and "野色:最後一繩才留 ★4不挑食(2475pt)" in P.keep_lines(V.plan("money", [1192], 2026, day, 40)), "顯示的還是淨利"

            # 券比打得完的多 → 確定收過的每一繩都放生、再打一場;可能沒收過的、對不上的照樣留;券剛好夠、全收齊、平常的活動狩獵都照舊(2027-01-01)
            assert [V.spare(n, 44) for n in (None, 0, 29, 30)] == [False, False, False, True] and V.spare(2, 0) and not V.spare(1, 0)
            have = [1192, 1197, 1199]
            re_, no_ = (V.plan("money", have, 2026, day, 44, n) for n in (34, 29))
            kept = lambda pl, *a, left=0: P.judge(pl, *a, "♂", ["白色"] * (2 + left), left)[0]
            for left in (0, 1, 2):
                assert not kept(re_, "野色", 4, "不挑食", False, left=left), "確定收過的"
            assert kept(no_, "野色", 4, "不挑食", False) and kept(re_, "灰色", 4, "不挑食", False) and kept(re_, "米色", 5, "挑食", True), "1/3 沒收過、沒資料的新豬"
            assert "野色:不留 ★4不挑食(2475pt)" in P.keep_lines(re_) and "再打一場" in P.keep_rule(re_) and "一律留" in P.keep_rule(no_)
            full_ = V.plan("money", [c["pNo"] for c in re_["candidates"]], 2026, day, 44, 34)
            assert not full_["reroll"] and kept(full_, "野色", 4, "不挑食", False) and not V.plan("blue", have, now=day, tickets=99)["reroll"]

            # 什麼時候用券
            st = lambda n=17, today=0, **k: put("hunt_state_blue.json", dict(tickets=dict(EVENT=n), auto_runs=dict(date=time.strftime("%Y-%m-%d"), n=today, EVENT=today), **k))
            HD.HERE = d
            opt = lambda t, done=(): (lambda o: o and (o["field"], bool(o["limited"])))(HD.event_option("blue", done, (), t))
            st()
            assert opt(now) == ("活動狩獵", False) and opt(now, ["EVENT"]) is None, "沒有預告 → 照平常"
            put("board.json", {"money": {"hunts": want, "news": "2026-12-28 19:00"}, "blue": {"news": "2026-12-27 19:00"}})
            assert "event_money_board.png" in B.news(now)[0] and "2027-01-01 12:00" in B.news(now)[0] and B.news(now + dt.timedelta(days=1)) == [], "換過內容 24 小時內請日報看一次圖"
            on = dt.datetime(2027, 1, 2, 0, 30)
            assert B.limited(now)[2] == 2026 and B.limited(dt.datetime(2027, 1, 3, 12, 1)) is None
            end = dt.datetime(2027, 1, 3, 12)
            assert [B.running(t) for t in (now, dt.datetime(2027, 1, 1, 11, 59), dt.datetime(2027, 1, 1, 12), on, end)] == [None, None, end, end, None]
            assert opt(now) is None is opt(dt.datetime(2027, 1, 1, 11, 59)) and opt(dt.datetime(2026, 12, 10)) == ("活動狩獵", False), "快開了 → 券留著"
            st(today=9)
            assert opt(on) == ("期間限定狩獵", True) == opt(on, ["EVENT"] * 4) and opt(on, ["EVENT"] * 5) is None and opt(dt.datetime(2027, 1, 3, 12, 1)) is None
            st(limited_fail=5)
            assert opt(on) == ("期間限定狩獵", True) and HD.event_result("blue", False, True) == 6 and opt(on) == ("活動狩獵", False), "一直進不去 → 改用平常的場地"
            assert HD.event_result("blue", True, True) == 0 == json.load(open(os.path.join(d, "hunt_state_blue.json"), encoding="utf-8"))["limited_fail"]
            st(n=0)
            assert opt(on) is None

            # 賺錢號:只有開著的兩天用活動券(使用者 2026-12-29),一樣先抓沒收過的;剛開、快關的幾分鐘不開新的;券多到打不完才先留空位
            put("hunt_state_money.json", dict(tickets=dict(EVENT=28)))
            st()
            mny, m = lambda t, done=(): HD.event_option("money", done, (), t), lambda k: dt.timedelta(minutes=k)
            a, b = dt.datetime(2027, 1, 1, 12), dt.datetime(2027, 1, 3, 12)
            assert (mny(on)["field"], mny(on)["new"], mny(on)["limited"]) == ("期間限定狩獵", 24, (a, b, 2026)) and mny(on, ["EVENT"] * 5) is None
            assert [bool(mny(t)) for t in (dt.datetime(2026, 12, 10), now, a, a + m(1), b - m(6), b - m(5), b + m(60))] == [False] * 3 + [True] * 2 + [False] * 2
            assert opt(b - m(6)) == ("期間限定狩獵", True) and opt(b - m(5)) == ("活動狩獵", False)
            assert [HD.limited_hold("money", t) for t in (a - m(241), a - m(240), a, a + m(1), on)] == [None, a, a, None, None] and HD.limited_hold("blue", a - m(60)) is None      # BLUE 17 張打得完
            put("hunt_state_money.json", dict(tickets=dict(EVENT=28), limited_fail=6))
            assert mny(on) is None, "一直進不去 → 賺錢號不改用平常的場地"

            # 補品種的備援只有 BLUE 有名冊,賺錢號不能拿來用
            os.mkdir(os.path.join(d, "logs"))
            y0 = time.strftime("%Y-")
            put("farm_state.json", {"pigs": [dict(no=9, bType=30, name="豬", note="01-01 12:40 hourly.py 補記 ★3")]})
            for acc, n in (("blue", 1), ("money", 0)):
                put(f"hunt_state_{acc}.json", dict(kept=[dict(time=y0 + "01-01 12:10", rare=3)]))
                assert len(HD.backfill(acc, {})) == n, acc
        finally:
            B.STATE, E.SHIPPED, E.WEB, E.STATE, HD.HERE = keep
            V._cache.pop("rows", None)
            P._ODDS.clear()

    # 地圖上多出來的那一塊;選券視窗是不是期間限定
    base = C.imread(os.path.join(C.TPL, "hunt_map.png"))
    img = np.full((1600, 900, 3), 200, np.uint8)
    img[400:1300] = np.repeat(np.repeat(base, 2, 0), 2, 1)
    assert A.new_on_map(img) is None
    img[1160:1280, 60:220] = (60, 40, 200)
    assert max(abs(a - b) for a, b in zip(A.new_on_map(img), (140, 1220))) < 6
    assert A.is_limited("期間限定狩獵|會出現月限定豬|一次會消費一張") and A.is_limited("2026年狩獵|消費") and not A.is_limited("特別活動狩獵|會出現月限定豬和特別活動豬的|一次會消費一張")

    # 場地在哪:另一個帳號找到的位置先試;開到別的場地要關掉;找到就記下來
    spots, keepA = [], {k: getattr(A, k) for k in ("shot", "ocr", "find_text", "text_of", "screen", "new_on_map", "hunt_state", "save_state", "time", "log")}
    tap0 = C.tap
    try:
        A.shot, A.ocr, A.screen, A.log, A.time = lambda *a: "", lambda *a: [], lambda: None, lambda *a: None, types.SimpleNamespace(sleep=lambda s: None)
        C.tap = lambda x, y: spots.append((x, y))
        here, saved = [None], []
        A.text_of, A.save_state = lambda b: "期間限定狩獵|一次會消費一張" if spots[-1] == here[0] else "特別活動狩獵|會出現月限定豬|一次會消費一張", lambda **k: saved.append(k)

        def look(at, told=None, label=None, new=None):
            spots.clear(), saved.clear()
            here[0], A.hunt_state = at, lambda acc=None: {"limited_xy": told} if told and acc == "money" else {}
            A.find_text, A.new_on_map = lambda *a: label, lambda img: new
            try:
                A.open_limited(None)
            except RuntimeError as e:
                return str(e)
            return [x for x in spots if x != A.DLG_CLOSE], saved[:]
        assert look((300, 900), told=[300, 900], label=(500, 700)) == ([(300, 900)], [{"limited_xy": [300, 900]}])
        assert look((500, 620), label=(500, 700), new=(140, 1220)) == ([(500, 700), (500, 620)], [{"limited_xy": [500, 620]}])
        assert look((140, 1220), told=[300, 900], new=(140, 1220))[0] == [(300, 900), (140, 1220)]
        assert "地圖上找不到" in look(None) and "打不開" in look(None, new=(140, 1220)) and spots.count(A.DLG_CLOSE) == 1
    finally:
        C.tap = tap0
        for k, v in keepA.items():
            setattr(A, k, v)

    # 巡場(兩個帳號):開著的兩天先用券、再輪到週任務的進貨;進不去 → 這輪照常進貨,而且叫醒 AI
    import game_guard as G
    assert "## 期間限定狩獵場" in open(os.path.join(HERE, "rules_full.md"), encoding="utf-8").read()
    order, need, did = [], [], []
    names = [(H, k) for k in ("run_py", "run_hunt", "record", "hunt_plan_lines", "stock_order_lines", "test_pick")] + [(HD, k) for k in (
        "event_option", "event_result", "backfill", "kept_since", "limited_hold", "mission_option")] + [(stock_plan, "rank"), (stock_plan, "best_buy"), (strategy, "get"), (W, "due"), (G, "refresh")]
    real = [(o, k, getattr(o, k)) for o, k in names]
    try:
        H.record, H.hunt_plan_lines, H.stock_order_lines, H.test_pick = lambda *a, **k: None, lambda x: [], lambda x: [], lambda *a: None
        H.run_py = lambda c, args, timeout=900: (0, (order.append("買"), "進貨 A級 第 1 頭 OK(小屋 7 頭)\n現況:\n點數 8900\n")[1] if args[0] == "buy.py" else "現況:\n點數 8000\n")
        HD.backfill, HD.kept_since, strategy.get = lambda a: [], lambda *a: set(), lambda a: dict(buy_grade="A", reserve_pt=0)
        stock_plan.rank, stock_plan.best_buy = lambda acc, pt, hunted, own: ([dict(kind="buy", grade="A", price=2000)], None), lambda o: o[0]
        left, rc, fails, lim, hold = [2], ["0"], [0], (dt.datetime(2027, 1, 1, 12), dt.datetime(2027, 1, 3, 12), 2026), [None]
        HD.event_option = lambda acc, done, own: owns.append(set(own)) or (dict(btn="EVENT", field="期間限定狩獵", limited=lim, acc=acc, why="") if left[0] > 0 else None)
        HD.limited_hold, HD.kept_since, back, owns = lambda acc: hold[0], lambda acc, t: {1199}, [None], []
        G.refresh = lambda money, t: (order.append("重"), rc.__setitem__(0, "0"), back[0])[2] if t == lim[0] else 1 / 0
        HD.event_result = lambda acc, ok, lim: fails.__setitem__(0, 0 if ok else fails[0] + 1) or fails[0]

        def run_hunt(c, o, did, need):
            order.append("獵")
            assert o["acc"] == ("money" if c["dev"] else "blue")
            left[0], o["rc"], o["said"] = left[0] - 1, rc[0][:1], "地圖上找不到期間限定狩獵場" if rc[0] == "2沒有" else ""
            return o["rc"] == "0", 0, o["rc"] == "0"
        H.run_hunt, W.due = run_hunt, lambda acc, kind, t=None: kind in due
        due, HD.mission_option = ["buy"], lambda acc, pt, own=(): dict(btn="NORMAL", field="草原", acc=acc, why="")

        def go(money, n=9, code="0", r=None):
            order.clear(), need.clear(), did.clear(), owns.clear()
            left[0], rc[0], back[0] = n, code, r
            st = {"equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00", "放牧場": True, "廣場上限": 6}}
            with contextlib.redirect_stdout(io.StringIO()):
                H.auto_steps(money, H.cfg(money), "現況:\n點數 9000\n", st, 4, did, need, auto=True, fed=[])
            return "".join(order)
        for money, rest in ((False, "買買買"), (True, "買")):          # 賺錢號一次買滿,假的 buy.py 每次只買到 1 頭
            assert go(money, 2) == "獵獵買" and not need and owns[:2] == [set(), {1199}], (order, owns)      # 第二場知道剛抓到什麼
            assert go(money, 9, "2") == "獵" + rest and len(need) == 1 and "01-03 12:00" in need[0] and "rules_full.md" in need[0], (order, need)
            assert go(money, 9, "2") == "獵" + rest and not need, "只在第一次失敗叫醒,之後照樣每輪再試"
            assert go(money, 9, "2沒有", (True, "回到小屋")) == "獵重獵獵獵" and not need and fails == [0], (order, need)      # 地圖上沒有 → 重開遊戲再找
            assert go(money, 9, "2沒有") == "獵重" + rest and len(need) == 1, "不能重開 → 照常進貨、叫醒 AI"
            fails[0], due[1:] = 0, ["hunt"]
            assert go(money, 9, "2沒有", (False, "停在更新畫面")) == "獵重" and len(need) == 1 and "回不到豬豬小屋:停在更新畫面" in need[0] and fails == [0], (order, need)
            assert go(money, 1) == ("獵買買" if not money else "獵獵買"), "活動券打完 → 賺錢號週任務的狩獵、BLUE 週任務的進貨"
            hold[0], due[1:] = lim[0], []
            assert go(money, 0) == "" and not need and "空 3 格先留著,等 01-01 12:00" in did[0], (order, did)
            hold[0] = None
    finally:
        for o, k, v in real:
            setattr(o, k, v)
    # 日報:第一次出貨的活動豬要寫出來(出貨紀錄的 new 只看圖鑑 1-6 卷)
    import daily_report as D
    row, r0 = lambda t, acc, name, price=None: json.dumps(dict(t=f"2027-01-{t}:00", account=acc, kind="ship", name=name, list_price=price), ensure_ascii=False), D.read
    try:
        D.read = lambda p: "\n".join([row("01T09:00", "money", "魔術師豬"), row("02T09:00", "money", "魔術師豬"), row("02T09:30", "money", "水星豬"), row("02T10:00", "money", "野豬", 3000),
                                      row("02T11:00", "money", "活動豬(沒資料 #1221)"), row("02T12:00", "money", "地獄三頭豬"), row("02T12:30", "blue", "金星豬"), row("03T09:00", "money", "金星豬")])
        assert D.new_events("2027-01-02 08:00", "2027-01-03 08:00", "money") == ["水星豬", "地獄三頭豬"] and D.new_events("2027-01-02 08:00", "2027-01-03 08:00", "blue") == ["金星豬"]
    finally:
        D.read = r0
    return "留券、先抓沒收過的、標章、找新場地、兩個帳號的巡場順序、日報"


def t_dates():
    """活動日期(2027-01-01):遊戲檔案的緞帶圖名 + 官方頁;官方頁還沒寫好先照平常的 6 天;同一場不重報;讀不到就沿用記過的。"""
    import datetime as dt
    import event_dates as E
    plist = "20261218_ribbon.png 20270108_ribbon.png 20270230_ribbon.png 2026_hunt_ribbon.png x20270108_ribbon.png 1120270301_ribbon.png"
    day = lambda *a: dt.datetime(2027, *a)
    assert E.ribbons(plist) == ([dt.datetime(2026, 12, 18, 12), day(1, 8, 12)], [2026]) and E.ribbons("") == ([], []), E.ribbons(plist)
    assert E.usual(day(1, 8, 12)) == dict(start="2027-01-08 12:00", end="2027-01-14 12:00", claim_from="2027-01-14 12:00", claim_to="2027-01-17 23:59")
    for t, want in (("活動日期||2026年9月22日12:00～9月28日12:00||||領取時間||2026年9月28日12:00～10月1日23:59", ("2026-09-22 12:00", "2026-09-28 12:00", "2026-09-28 12:00", "2026-10-01 23:59")),
                    ("活動期間|||2026/11/20(12:00)〜11/26(12:00)||領取期間||2026年11月26日(12:00)～11月29日(23:59)", ("2026-11-20 12:00", "2026-11-26 12:00", "2026-11-26 12:00", "2026-11-29 23:59")),
                    ("活動日期12/29(12:00)~1/4(12:00)", ("2026-12-29 12:00", "2027-01-04 12:00", None, None)), ("下次活動預告||活動期間||1/8(12:00)~1/14(12:00)", (None,) * 4)):
        assert E.periods(t, dt.datetime(2026, 12, 1)) == want, (t, E.periods(t, dt.datetime(2026, 12, 1)))
    assert [E.kind_of(t) for t in ("幸運骰子出貨", "幸運寶箱", "BINGO", "出貨種類集章", "10000kg", "出貨40頭", "")] == ["骰子", "寶箱", "賓果", "集章", "體重", "出貨", ""]
    for t, want, two in (("相應之道具||出貨80頭||||金系統圖|||(系統圖)||出貨|60|頭||飛行卡車||(出貨卡車)||出貨20頭||稀有狩獵券(1張)||(道具)||再出貨||20頭||即可完成||每出貨10頭豬即會隨機追加||(191〜200話)|||聖誕節變裝豬豬||雙眼皮豬||復刻!!||甜點豬||很man的豬||老豬||蟋蟀豬||NEW!!||活動詳細",
                          ["80 頭:金系統圖", "60 頭:飛行卡車(出貨卡車)", "20 頭:稀有狩獵券(1張)"], ["雙眼皮豬", "甜點豬", "很man的豬", "老豬", "蟋蟀豬"]),
                         ("10000kg以上||摩艾與堆石矮牆||(豬豬小屋柵欄)||還有||10000kg||即可達成||2500kg||香菇組合||(道具)||還有||2500kg||即可達成||活動詳情", ["10000 kg:摩艾與堆石矮牆(豬豬小屋柵欄)", "2500 kg:香菇組合"], []),
                         ("9賓果||威尼斯街景||(豬豬小屋背景)||1賓果||稀有狩獵券3張||(道具)||參加獎||香菇組合||(道具)||活動詳情", ["9 賓果:威尼斯街景(豬豬小屋背景)", "1 賓果:稀有狩獵券3張", "參加獎:香菇組合"], []),
                         ("|完成集章獎||出貨集章卡裡指定的所有豬豬||溪流清潔豬||(清潔豬)||還有||9種類||即可完成||出貨50頭||白藤花||(豬豬小屋的花壇)||活動詳情", ["集滿:溪流清潔豬", "50 頭:白藤花(豬豬小屋的花壇)"], []), ("", [], [])):
        assert (E.prizes_of(t), E.double_of(t)) == (want, two), (t, E.prizes_of(t), E.double_of(t))
    import urllib.error
    had = E.urllib.request.urlopen                                # 那天沒有頁("")和連不上(None)要分得出來:連不上才不再往後看
    try:
        for err, want in ((urllib.error.HTTPError("u", 404, "x", {}, io.BytesIO()), ""), (urllib.error.URLError("x"), None), (TimeoutError(), None)):
            E.urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(err)
            assert E.fetch(day(1, 8, 12)) == want and E.read_page(day(1, 8, 12)) == "", err
    finally:
        E.urllib.request.urlopen = had
    keep, asked, web, read = E.STATE, [], {}, []
    with tempfile.TemporaryDirectory() as d:
        try:
            E.STATE = os.path.join(d, "list.json")
            go = lambda now, p=plist, **k: E.refresh(now, plist=lambda: asked.append(1) or p, page=lambda a: read.append(a) or web.get(a, ""), **k)
            assert go(day(1, 1, 15)) == ["下一場活動 01-08 12:00 ~ 01-14 12:00,到時自動報名"] and go(day(1, 1, 20)) == [] and len(asked) == 1, asked
            e, = E.events()
            assert (e["start"], e["end"], e["claim_to"], e.get("kind")) == (day(1, 8, 12), day(1, 14, 12), day(1, 17, 23, 59), None) and E.hunts() == [(day(1, 1, 12), day(1, 3, 12), 2026)], e
            web[day(1, 8, 12)] = "活動日期||2026年12月18日(12:00)～12月24日(12:00)|總體重"                       # 別場的頁 → 不採用
            assert go(day(1, 2, 8)) == [] and not E.events()[0].get("kind") and len(asked) == 2
            st = E.load()
            st["events"]["2027-01-08"]["kind"] = "體重"                                                          # 先手動記了種類 → 官方頁寫好時照樣要讀
            E.save(st)
            web[day(1, 8, 12)] = "活動日期||2027年1月8日(12:00)～1月15日(12:00)||總體重||2500kg||香菇組合||(道具)||領取時間||2027年1月15日(12:00)～1月18日(23:59)"
            assert go(day(1, 5, 13), "") == []                                                                  # 緞帶清單沒讀到 → 記過的活動還在,官方頁照樣補上
            e, = E.events()
            assert (e["end"], e["claim_from"], e["claim_to"], e["kind"], e["prizes"]) == (day(1, 15, 12), day(1, 15, 12), day(1, 18, 23, 59), "體重", ["2500 kg:香菇組合"]) and E.hunts(), e
            typo = {"2027-04-02": E.usual(day(4, 2, 12))}                                                        # 官方頁的領獎時間打錯(2026-04-03 真的有過)→ 照規律
            web[day(4, 2, 12)] = "活動日期||2027年4月2日(12:00)～4月9日(12:00)||出貨80頭||領取時間||2027年4月9日2:00～4月12日0:00"
            E.save(dict(E.load(), events=dict(E.load()["events"], **typo)))
            assert go(day(1, 5, 14), "", force=True) == [] and [E.events()[1][k] for k in ("end", "claim_from", "claim_to", "prizes")] == [day(4, 9, 12), day(4, 9, 12), day(4, 12, 23, 59), []], E.events()
            web[day(4, 2, 12)] = web[day(4, 2, 12)].replace("出貨80頭", "出貨80頭||金系統圖||(系統圖)")                # 獎品後來才寫上去 → 下次讀到
            assert go(day(1, 5, 15), "", force=True) == [] and E.events()[1]["prizes"] == ["80 頭:金系統圖"]
            n = len(read)
            assert go(day(1, 6, 13), "") == [] and len(read) == n and E.events()[0]["prizes"] == ["2500 kg:香菇組合"]       # 讀好了就不再讀
            assert go(day(1, 30), "") == [] and len(E.events()) == 1 and go(day(1, 30, 1), force=True) == []       # 過了 10 天就丟掉;過去的緞帶不再記
        finally:
            E.STATE = keep
    return "緞帶、官方頁、沿用、丟掉"


def t_board():
    """活動看板(2027-01-01):視窗怎麼按(要花錢的不按)、報名/領獎有沒有成、什麼時候看、幾次沒成才叫醒 AI、骰子活動提醒、沒預告的狩獵場。"""
    import datetime as dt
    import event_board as B, event_dates as E
    day = lambda *a: dt.datetime(2027, *a)
    words = {"你想參加這個活動嗎?|參加|活動詳細": "join", "已經參加過了": "joined", "獲得了|【香菇】|×1|領取獎品": "won", "恭喜您中獎了!": "won", "獲得了|【券】|感謝您本次參加我們的活動": "won",
             "沒有獲得道具|感謝您本次參加我們的活動": "none", "非常遺憾|本次並沒有中獎": "none", "感謝您本次參加我們的活動": "none", "沒有普通骰子|購買特別骰子嗎": "bad", "獲得了|請填寄送地址": "bad", "活動詳細": ""}
    assert all(B.what(t) == k for t, k in words.items()), {t: B.what(t) for t in words}

    def play(screens, claiming=False):
        """screens = [(種類, 文字, {鈕: 位置}), …];每按一下換下一張,最後一張一直在。"""
        todo, taps = list(screens), []

        def see():
            k, t, btn = todo[0]
            if k in ("joined", "") and len(todo) > 1:      # 自己會消失 / 換畫面中
                todo.pop(0)
            return k, t, lambda *w: next((xy for x in w for s, xy in btn.items() if re.fullmatch(x, s)), None)

        def tap(x, y):
            taps.append((x, y))
            len(todo) > 1 and todo.pop(0)
        return B.handle(see, tap, claiming, lambda s: None), taps
    join, page, pen = ("join", "想參加", {"參加": (451, 857), "活動詳細": (450, 1025)}), ("page", "", {}), ("pen", "", {})
    won, none = ("won", "獲得了|【香菇組合】|×1|領取奘品", {"領取奘品": (452, 990)}), ("none", "感謝您", {"關閉": (300, 990)})
    r, taps = play([join, ("", "", {}), ("joined", "已經參加過了", {}), pen])
    assert (r["end"], r["join"], r["joined"], taps) == ("pen", 1, True, [(451, 857)]), (r, taps)
    assert play([("join", "想參加", {}), page])[1] == [B.JOIN_XY] and play([page]) == (dict(end="page", join=0, joined=False, got=[], none=False, odd=""), [])
    r, taps = play([won, none, pen], True)
    assert r["got"] == [won[1]] and r["none"] and taps == [(452, 990), (300, 990)] and B.prize(won[1]) == "香菇組合 ×1", (r, taps)
    shut = {"關閉": (776, 1113), "活動詳細": (124, 1113)}
    assert play([("card", "", shut), pen])[1] == [(776, 1113)] and play([("card", "", shut), won, ("card", "", shut), pen], True)[1] == [B.CARD_XY, (452, 990), (776, 1113)]
    r, taps = play([("bad", "購買特別骰子嗎", {"購買": (450, 987)})])
    assert taps == [] and (r["end"], r["odd"]) == ("bad", "購買特別骰子嗎"), (r, taps)                 # 不能按的:固定位置也不按
    assert play([("bad", "購買", {"購買": (450, 987), "關閉": (450, 1060)}), pen])[1] == [(450, 1060)]
    r, taps = play([("", "奇怪的畫面", {"開始": (450, 800)})])
    assert taps == [] and r["odd"] == "奇怪的畫面" and len(play([join] * 9)[1]) == 3                  # 認不得 → 不按;「參加」最多按 3 次

    import numpy as np
    img, C = np.random.default_rng(2).integers(0, 255, (1600, 900, 3), np.uint8), __import__("clean")         # 賓果卡整張一起讀,一個字都沒讀到 → 下面那排鈕單獨再讀
    H = types.SimpleNamespace(C=types.SimpleNamespace(cv2=C.cv2, popup=lambda i: None, pen_tab=lambda i: False), screen=lambda: img, btn=lambda i, n: None, text_of=lambda b: "|".join(x[4] for x in b),
                              ocr=lambda i, box: [(581, 1097, 63, 29, "關閉")] if box == B.CARD_ROW else [])
    k, t, at = B.look(H, img, lambda i: None)
    assert (k, t, at("關閉")) == ("card", "", (612, 1111))

    keep = B.STATE, E.STATE
    with tempfile.TemporaryDirectory() as d:
        try:
            B.STATE, E.STATE = os.path.join(d, "b.json"), os.path.join(d, "e.json")
            put = lambda kind, **k: json.dump({"events": {"2027-01-08": dict(E.usual(day(1, 8, 12)), kind=kind)}, **k}, open(E.STATE, "w", encoding="utf-8"))
            put("體重", hunts=[2026])
            old = dict(checked="2027-01-08 11:58", joined="2026-12-18 12:00")
            t = lambda s, *a: (B.due(s, day(*a)), B.urgent(s, day(*a)))
            assert t(old, 1, 8, 11, 59) == (False, False) and t(old, 1, 8, 12, 0) == (True, True) and t({}, 1, 8, 12, 1)[0]
            tried = dict(old, checked="2027-01-08 12:38", tries={"open 2027-01-08 12:00": 1})
            assert t(tried, 1, 8, 12, 50) == (False, False) and t(tried, 1, 8, 13, 26) == (True, True)
            gave = dict(tried, tries={"open 2027-01-08 12:00": 3})
            assert t(gave, 1, 8, 14, 14) == (False, False) and t(gave, 1, 8, 18, 40) == (True, True)
            done = dict(tried, joined="2027-01-08 12:00", tries={})
            assert t(done, 1, 8, 20) == (False, False) and t(done, 1, 9, 12, 38) == (True, False)              # 報名後:每天 12:05 後看一次,不用排在出貨前
            assert t(dict(done, checked="2027-01-14 11:50"), 1, 14, 12, 1) == (True, False)                     # 結束了 → 馬上領
            assert [B.stuck(dict(tried, tries={"open 2027-01-08 12:00": n}), day(1, 8, 14)) for n in (1, 2, 3)] == [None, day(1, 8, 12), None] and B.stuck(done, day(1, 8, 14)) is None
            assert [round(B.opening(x)) for x in (day(1, 8, 11, 50), day(1, 8, 11, 58), day(1, 8, 12))] == [0, 140, 0]
            assert [B.closing(x) for x in (day(1, 1, 11), day(1, 2), day(1, 5), day(1, 10), day(1, 14, 12))] == [None, day(1, 3, 12), None, day(1, 14, 12), None]
            # 看板頁讀到的日期差一點點 → 用官方的,不會變成另一場;官方沒有的活動才用看板頁的
            odd = dict(start="2027-01-08 12:00", end="2027-01-14 12:00", claim_from="2027-01-14 12:00", claim_to="2027-01-19 23:59")
            assert B.stage(odd, day(1, 18)) == (None, None) and B.stage(odd, day(1, 15))[1]["claim_to"] == day(1, 17, 23, 59)
            assert B.stage(dict(start="2027-02-01 12:00", end="2027-02-07 12:00"), day(2, 2))[0] == "open" and B.stage({}, day(2, 2)) == (None, None)

            one = lambda **k: dict(dict(end="pen", join=0, joined=False, got=[], none=False, odd=""), **k)
            s = dict(checked="2027-01-08 12:38", board="活動已報名 ×0")
            assert B.settle(s, [one(join=1, joined=True), one(end="page")], day(1, 8, 12, 38)) == ["自動:報名活動(體重活動,到 01-14 12:00;之後出的貨都算)"] and (s["joined"], s["joined_at"]) == ("2027-01-08 12:00", "2027-01-08 12:38")
            assert B.settle(s, [one(end="page")], day(1, 9, 12, 38)) == [] and B.short("x", day(1, 9)) == "體重活動還沒報名(每輪都會再試)(至 01/14 12:00)"
            s = dict(board="活動即將開始|還有1分鐘")                                                              # 剛開始還是預告 → 不算失敗;半小時後還是 → 算
            assert B.settle(s, [one(end="page")], day(1, 8, 12, 1)) == [] and not s.get("joined") and not s.get("tries")
            lines = [B.settle(s, [one(end="page")], day(1, 8, h, 38), "blue") for h in (12, 13, 14, 20)]
            assert not s.get("joined") and [len(x) for x in lines] == [1, 1, 2, 1] and lines[2][1].startswith("需要AI:活動報名連續 3 次沒成功") and "rules_full.md" in lines[2][1], lines
            assert len(B.settle(s, [one(end="page")], day(1, 9, 2), "blue")) == 2 and B.tries(s, *B.stage(s, day(1, 9, 2))) == 5      # 隔天再叫一次
            s = dict(board="活動結束")
            assert len(B.settle(s, [one(end="page")], day(1, 14, 12, 38))) == 1 and not s.get("claimed")
            out = B.settle(s, [one(got=["獲得了|【香菇組合】|×1"]), one(end="page")], day(1, 14, 13, 26))
            assert out == ["自動:領取活動獎勵(香菇組合 ×1)"] and s["claimed"] == "2027-01-08 12:00" and s["tries"] == {}, (out, s)
            s = {}
            assert B.settle(s, [one(none=True)], day(1, 14, 12, 38)) == [] and s["claimed"]                       # 沒達標 = 領完了
            assert B.settle({"tries": 3, "asked": True}, [one(end="", odd="回不到豬豬小屋")], day(1, 14, 12, 38))[0].startswith("領活動獎勵沒成功(第 1 次")      # 舊的記法也讀得懂
            s, form = {}, [one(end="bad", odd="恭喜|請填寄送地址")]                                                # 活動之間的第二次領獎(周年):要填地址的 → 一週叫一次 AI;能領的照領
            assert [len(B.settle(s, form, day(2, d, 12, 38), "blue")) for d in (23, 24, 25)] == [1, 0, 0] and B.settle(s, form, day(3, 2, 12, 38))[0].startswith("需要AI:活動看板跳出要填資料")
            assert B.settle({}, [one(got=["獲得了|【松露】|×1"]), one()], day(2, 24, 12, 38)) == ["自動:領取活動獎勵(松露 ×1)"]

            wall, lost = threading.Barrier(2), []                                                               # 兩個帳號同時寫:誰都不會蓋掉誰

            def many(acc):
                wall.wait()
                for i in range(25):
                    B.save(acc, dict(n=i))
                    lost.extend([acc] * (B.load().get(acc, {}).get("n") != i))
            ts = [threading.Thread(target=many, args=(a,)) for a in ("blue", "money")]
            [x.start() for x in ts], [x.join() for x in ts]
            assert not lost and not [x for x in os.listdir(d) if x.endswith((".lock", ".tmp"))], lost

            # 骰子、寶箱:免費的要用掉 → 滿一天、最後 5 小時各提醒一次;報名後平常不點看板,領獎時才點
            put("骰子")
            B.save("blue", dict(joined="2027-01-08 12:00", checked="2027-01-08 12:40"))
            said = [len(B.remind("blue", day(*x))) for x in ((1, 8, 20), (1, 9, 12, 38), (1, 10, 12), (1, 14, 7, 30), (1, 14, 8), (1, 14, 12))]
            assert said == [0, 1, 0, 1, 0, 0] and B.remind("money", day(1, 9, 13)) == [], said
            st = B.load()["blue"]
            assert not B.due(st, day(1, 11, 12, 38)) and B.due(st, day(1, 14, 12, 1)) and B.short("blue", day(1, 9)) == "骰子活動已報名 0頭(至 01/14 12:00)"
            assert B.short("blue", day(1, 5, 13)) == "骰子活動 01/08 12:00 開始(自動報名)" and B.short("blue", day(1, 2)) == "" == B.short("blue", day(1, 20))

            # 期間限定狩獵場:看板沒讀到也知道(圖名);連圖名都沒有 → 地圖上看到就記兩天
            put("體重", hunts=[2026])
            assert B.limited(day(1, 1, 15)) == (day(1, 1, 12), day(1, 3, 12), 2026) and B.found_open("blue", day(1, 1, 15)) is None and B.running(day(1, 3, 12)) is None
            put("體重")
            assert "開到 01-03 12:00" in B.found_open("blue", day(1, 1, 15)) and B.running(day(1, 2)) == day(1, 3, 12) and B.news(day(1, 1, 16)) and B.found_open("blue", day(1, 1, 16)) is None
            assert B.found_open("money", day(1, 3, 12, 40)) is None and B.found_open("money", day(1, 9)) is None          # 剛關掉、地圖還沒換 → 不是新的一場
            assert B.found_open("money", day(2, 5, 9)) and B.limited(day(2, 5, 9)) == (day(2, 4, 12), day(2, 6, 12), 2026)
            argv, sys.argv = sys.argv, ["hunt_auto.py", "blue", "日本", "普通", "--buy-normal"]      # 和 t_hunt 一樣(只會載入一次)
            try:
                import hunt_auto as A
            finally:
                sys.argv = argv
                os.environ["MUMU_DEV"] = "127.0.0.1:1"
            put("體重")
            os.remove(B.STATE)
            wrote, had = [], [(A, k, getattr(A, k)) for k in ("new_on_map", "ocr", "shot", "log", "history")]
            try:
                A.shot, A.log, A.history = (lambda *a, **k: None), (lambda m: None), wrote.append
                for spot, text, n in ((None, "期間限定狩獵", 0), ((223, 1248), "特別活動狩獵|全球狩獵", 0), ((223, 1248), "特別活動狩獵|期問限定狩", 1), ((223, 1248), "期問限定狩", 1)):
                    A.new_on_map, A.ocr = lambda img: spot, lambda img, box: [(0, 0, 9, 9, text)]
                    A.unknown_limited("地圖")
                    assert len(wrote) == n, (spot, text, wrote)                                        # 平常的地圖不算;看到了只記一次
            finally:
                for o, k, v in had:
                    setattr(o, k, v)
        finally:
            B.STATE, E.STATE = keep
    return "視窗、報名、領獎、提醒、狩獵場"


def load_sweeper():
    """匯入 sweeper.py:它會換資料夾、改環境變數、把子程序設成不開視窗 → 都還原。"""
    cwd, env, popen = os.getcwd(), os.environ.get("MUMU_DEV"), __import__("subprocess").Popen.__init__
    try:
        import sweeper
    finally:
        os.chdir(cwd)
        __import__("subprocess").Popen.__init__ = popen
        os.environ.pop("MUMU_DEV", None) if env is None else os.environ.__setitem__("MUMU_DEV", env)
    return sweeper


def t_tell():
    """活動開始前一天用 Telegram 通知使用者(2027-01-01):一場一則、晚知道的馬上傳、開始了就不傳;記不進去不傳、沒交出去再傳;不用報名的從官方頁抓;只有 BLUE 傳。"""
    import datetime as dt
    import event_board as B, event_dates as E, event_tell as T, mumu_poop, notify, soft_retry
    S, day = load_sweeper(), lambda *a: dt.datetime(2027, *a)
    web, asked, sent, said = {}, [], [], []
    keep = [(o, k, getattr(o, k)) for o, k in ((B, "STATE"), (E, "STATE"), (T, "STATE"), (E, "fetch"), (notify, "send"), (S, "MONEY"), (S, "log"), (S, "last_round"), (S, "tell_user"), (mumu_poop, "pen_node"), (soft_retry, "_load"))]
    with tempfile.TemporaryDirectory() as d:
        try:
            B.STATE, E.STATE, T.STATE = (os.path.join(d, x) for x in ("b.json", "e.json", "t.json"))
            E.fetch = lambda a: asked.append(a) or web.get(a, "")
            good = notify.send = lambda title, html, until=0: sent.append((title, notify.to_text(html)))

            def put(*ev, **k):
                with open(E.STATE, "w", encoding="utf-8") as f:
                    json.dump({"events": {x["start"][:10]: x for x in ev}, **k}, f)

            def walk(a, b):                         # 跟 sweeper.py 一樣每 5 分鐘叫一次 → [(什麼時候, 標題)]
                out = []
                while a < b:
                    out += [(a, x) for x in T.tell(a)]
                    a += dt.timedelta(minutes=5)
                return out
            put(dict(E.usual(day(1, 8, 12)), kind="體重", prizes=["4500 kg:九重葛(花壇)", "2500 kg:香菇組合"], double=[]), hunts=[2026])
            got = walk(day(1, 5, 0, 3), day(1, 8, 18))
            assert got == [(day(1, 7, 12, 3), "📅 明天 12:00 活動開始|總體重")] and len(sent) == 1, got                # 正開著的狩獵場不講
            assert sent[0][1] == ("<b>時間</b> 01/08(五)12:00 ~ 01/14(四)12:00\n<b>領獎</b> 到 01/17(日)23:59\n<b>玩法</b> 出貨的豬加起來夠重就有獎\n<b>獎勵</b>\n• 4500 kg:九重葛(花壇)\n• 2500 kg:香菇組合\n\n"
                                  "<b>BLUE、賺錢號</b> 自動報名、先衝活動、領獎\n<b>你自己的帳號</b> 先報名再出貨,報名前出的不算\n\n圖和細節:點遊戲小屋上方的活動看板"), sent[0][1]
            assert day(1, 8, 12) not in asked and 20 < len(asked) < 60, len(asked)                                  # 知道的那天不用看網頁;一天看 4 次
            put(E.usual(day(2, 12, 12)))                                                                            # 晚知道的:還沒開始就馬上傳,開始了不傳;官方頁還沒寫也要傳
            assert T.tell(day(2, 12, 9)) == ["📅 今天 12:00 活動開始"] and T.tell(day(2, 12, 9, 5)) == [] and "照以前的規律" in sent[-1][1] and "<b>獎勵</b> 官方還沒公布" in sent[-1][1]
            put(E.usual(day(3, 5, 12)))
            assert T.tell(day(3, 5, 12)) == [] and len(sent) == 2
            # 每一種活動都寫得出來、Telegram 收得下
            for i, k in enumerate(list(T.KINDS) + [k for _, k in E.KINDS] + ["沒看過的"]):
                title, html = T.notice(dict(start=day(4, 2, 12), end=day(4, 8, 12), claim_to=day(4, 11, 23, 59), kind=k, prizes=["20 頭:香菇組合"], double=["老豬", "海豬"], src="活動"), day(3, 25))
                assert title.startswith("📅 04/02(五)12:00 活動開始") and "<b>算 2 頭</b> 老豬、海豬<br><br>" in html and "• 20 頭:香菇組合<br>" in html and (k in T.KINDS) == ("|" in title) and len(title + html) < 600 and set(re.findall("<[^>]*>", html)) == {"<b>", "</b>", "<br>"}, (title, html)
            assert {k for _, k in E.KINDS} <= set(T.KINDS)

            # 期間限定狩獵場:兩個帳號的看板都讀到(差一點點)+ 圖名 → 一則
            put(hunts=[2027])
            with open(B.STATE, "w", encoding="utf-8") as f:
                json.dump({"blue": {"hunts": [{"from": "2028-01-01 12:00", "to": "2028-01-03 12:00", "year": 2027}]}, "money": {"hunts": [{"from": "2028-01-01 12:30", "to": "2028-01-03 12:00", "year": 2027}]}}, f)
            web[dt.datetime(2028, 1, 1, 12)] = "<img src='hunt.png'>"                                               # 官方頁也放了圖 → 還是一則
            got = walk(day(12, 31, 6, 1), dt.datetime(2028, 1, 1, 14))
            assert got == [(day(12, 31, 12, 1), "📅 明天 12:00 活動開始|2027 年狩獵")] and "活動券先留著" in sent[-1][1] and "看板" not in sent[-1][1] and "獎勵" not in sent[-1][1], got

            # 不用報名的:遊戲檔案裡沒有,官方頁只有一張圖(活動券 2 倍);空的頁不算
            web[day(5, 29, 12)], web[day(5, 30, 12)] = '<img src="image/gm_Eticket270529_cnt.png">', "DB Error"
            put(), os.remove(B.STATE)
            assert walk(day(5, 27, 9, 1), day(5, 31)) == [(day(5, 28, 12, 1), "📅 明天 12:00 活動開始|活動券 2 倍")] and "不用報名" in sent[-1][1] and "照常出貨" in sent[-1][1] and "你自己" not in sent[-1][1] and "公布" not in sent[-1][1]
            web[day(6, 9, 12)] = "<img src='a.png'>出貨80頭"                                                        # 官方頁有、遊戲檔案沒有
            assert T.tell(day(6, 8, 13)) == ["📅 明天 12:00 活動開始|出貨頭數"] and "遊戲檔案裡沒有這一場" in sent[-1][1]
            web[day(6, 12, 12)] = "<img src='a.png'>出貨80頭"
            T.tell(day(6, 9, 20))
            put(dict(E.usual(day(6, 12, 12)), kind="賓果", prizes=[]))                                               # 之後遊戲檔案也有了 → 用遊戲檔案的,一則
            assert [x for _, x in walk(day(6, 11, 11, 1), day(6, 12, 14))] == ["📅 明天 12:00 活動開始|賓果"]
            E.fetch = lambda a: asked.append(a)                                                                     # 連不上:記過的還在,一次只試一天
            T.save(dict(pages={"2027-07-02 12:00": T.TWICE}))
            asked.clear()
            assert T.tell(day(7, 1, 13)) == ["📅 明天 12:00 活動開始|活動券 2 倍"] and len(asked) == 1, asked

            # 沒交出去 → 下次再傳;記不進去 → 不傳(不然每 5 分鐘傳一則)
            put(dict(E.usual(day(8, 20, 12)), kind="出貨", prizes=["80 頭:金系統圖"]))
            n, notify.send = len(sent), lambda *a, **k: 1 / 0
            for _ in range(2):
                try:
                    T.tell(day(8, 19, 13))
                    assert False, "要把錯誤丟出去給 sweeper.py 記"
                except ZeroDivisionError:
                    pass
            notify.send = good
            assert len(T.tell(day(8, 19, 13, 5))) == 1 and T.tell(day(8, 19, 13, 10)) == [] and len(sent) == n + 1
            put(dict(E.usual(day(9, 17, 12)), kind="排名"))
            T.save(dict(looked="2027-09-16 12:50"))                                                                 # 剛看過官方頁 → 下一次寫檔就是記這一則
            real, T.save = T.save, lambda x: 1 / 0
            try:
                T.tell(day(9, 16, 13))
                assert False, "記不進去要丟錯誤"
            except ZeroDivisionError:
                pass
            T.save = real
            assert len(sent) == n + 1 and len(T.tell(day(9, 16, 13, 5))) == 1 and len(sent) == n + 2
            n += 1

            # sweeper.py:只有 BLUE 傳;通知出錯不影響掃除機檢查
            S.log, S.last_round, mumu_poop.pen_node, soft_retry._load = said.append, (lambda: 1 / 0), (lambda tag: True), dict
            T.save({})
            put(dict(E.usual((dt.datetime.now() + dt.timedelta(hours=20)).replace(minute=0)), kind="體重"))
            S.MONEY = True
            assert S.main() == 0 and len(sent) == n + 1 and said == ["最後一輪沒叫成:division by zero", "掃除機正常"], said
            S.MONEY = False
            said.clear()
            assert S.main() == 0 and len(sent) == n + 2 and said[1].startswith("通知使用者:📅 ") and said[2:] == ["掃除機正常"], said
            said.clear()
            S.tell_user = lambda: 1 / 0
            assert S.main() == 0 and said[1:] == ["活動通知沒傳成:division by zero", "掃除機正常"], said
            assert not any("http" in x for m in sent for x in m), "不附連結(使用者點開是 403)"
        finally:
            for o, k, v in keep:
                setattr(o, k, v)
    return "一場一則、晚知道、狩獵場、活動券 2 倍、沒交出去、記不進去、只有 BLUE"


def t_plan():
    """活動期間先把活動做完(2027-01-01 使用者要求,兩帳號):看板和自己的紀錄怎麼算進度、還要買幾頭、買哪一級、夠了就停、什麼時候不留豬;兩個帳號的進貨真的照做。"""
    import datetime as dt
    import event_board as B, event_dates as E, event_plan as P, feed10, hourly as H, hunt_daily, stock_plan, weekly_goal as W
    day = lambda *a: dt.datetime(2027, 1, *a)
    faces = {"活動已報名|×98": (98, "頭"), "活動已報名|4523.5kg": (4523.5, "kg"), "活動已報名|lOOl5.Okg": (10015.0, "kg"), "活動已報名98OO,5kg": (9800.5, "kg"), "活動已報名|O.Okg": (0, "kg"),
             "活動已報名|23|×45": (45, "頭"), "活動即將開始|還有3天": None, "活動已報名": None, "kg": None, "": None, None: None}
    assert {t: P.face(t) for t in faces} == faces, {t: P.face(t) for t in faces}
    import numpy as np, pen_label as L
    real, tried, img = L._ocr, [], np.zeros((1600, 900, 3), np.uint8)      # 看板沒讀到數字 → 換放大倍率再試;都沒有 → 第一次讀到的字
    try:
        for said, want in ((["活動已報名|×98"], "活動已報名|×98"), (["活動已報名", OSError(), "活動已報名|×9"], "活動已報名|×9"), (["活動已報名", "活動", ""], "活動已報名")):
            tried.clear()

            def _ocr(crop, scale):
                tried.append((crop.shape[:2], scale))
                if isinstance(x := said[len(tried) - 1], Exception):
                    raise x
                return x
            L._ocr = _ocr
            assert L.board(img) == want and tried == [((160, 270), k) for k in (2, 4, 3)][:len(said)], (want, tried)
        assert L.board(None) == ""
    finally:
        L._ocr = real
    keep = [(o, k, getattr(o, k)) for o, k in ((B, "STATE"), (E, "STATE"), (P, "HERE"), (H, "run_py"), (H, "record"), (H, "run_hunt"), (H.strategy, "get"), (H, "test_pick"), (H, "hunt_plan_lines"), (H, "stock_order_lines"),
                                               (stock_plan, "rank"), (stock_plan, "best_buy"), (hunt_daily, "event_option"), (hunt_daily, "backfill"), (hunt_daily, "kept_since"), (hunt_daily, "limited_hold"), (W, "due"), (P, "buy"))]
    with tempfile.TemporaryDirectory() as d:
        try:
            B.STATE, E.STATE, P.HERE = os.path.join(d, "b.json"), os.path.join(d, "e.json"), d

            def event(kind, *prizes):               # 換一場活動:還沒報名、紀錄清空
                for f in os.listdir(d):
                    os.remove(os.path.join(d, f))
                with open(E.STATE, "w", encoding="utf-8") as f:
                    json.dump({"events": {"2027-01-08": dict(E.usual(day(8, 12)), kind=kind, prizes=list(prizes))}}, f)

            def ship(t, n=1, acc="blue", kind="ship"):
                with open(os.path.join(d, "events.jsonl"), "a", encoding="utf-8") as f:
                    f.writelines(json.dumps({"t": f"2027-01-{t}", "account": acc, "kind": kind, "name": "豬"}) + "\n" for _ in range(n))
            join = lambda acc="blue": B.save(acc, dict(joined="2027-01-08 12:00", joined_at="2027-01-08 12:38"))
            done = lambda t: P.status("blue", (), t)["have"]

            # 開始前 1 小時到開始後 2 小時還沒報名 → 長成的先留著;報名了就不用等
            event("出貨", "80 頭:金系統圖", "20 頭:香菇組合")
            assert [bool(P.waiting("blue", day(8, *t))) for t in ((10, 59), (11, 0), (13, 59), (14, 0))] == [False, True, True, False] and P.waiting("blue", day(8, 11, 30)) == day(8, 12)
            assert P.current("blue", day(8, 13)) is None and P.status("blue", (), day(8, 13)) is None and P.buy("blue", [], 9999, day(8, 13)) is None and P.short("blue", day(8, 13)) == ""
            join()
            assert P.waiting("blue", day(8, 13)) is None and P.waiting("money", day(8, 13)) and P.status("blue", (), day(8, 11, 59)) is None and P.status("blue", (), day(14, 12)) is None

            # 進度:報名後自己出的;看板讀得到就用看板的(使用者自己出的也算在內),之後出的再加上去
            ship("08T12:10:00", 4), ship("08T12:50:00", 3), ship("08T12:51:00", 5, "money"), ship("08T12:52:00", 2, kind="buy")
            assert done(day(8, 13)) == 3 and P.short("blue", day(8, 13)) == "3/80頭"
            assert P.note("blue", "活動已報名|×5", day(8, 13)) and done(day(8, 13)) == 5
            ship("08T13:30:00", 2)
            assert done(day(8, 14)) == 7 and not P.note("blue", "活動已報名|×75", day(8, 14)) and done(day(8, 14)) == 7, "差太多 → 先不採用"
            assert not P.note("blue", "活動已報名|×8", day(8, 14, 48)) is False and done(day(8, 15)) == 8, "上次是讀錯 → 這次照正常的"
            assert not P.note("blue", "活動已報名|×3", day(8, 15)) and not P.note("blue", "活動已報名", day(8, 15)) and not P.note("blue", "活動已報名|800.5kg", day(8, 15)) and done(day(8, 15)) == 8
            assert not P.note("blue", "活動已報名|×70", day(8, 16)) and P.note("blue", "活動已報名|×70", day(8, 16, 48)) and done(day(8, 17)) == 70, "連兩次都這樣 → 使用者自己也出了很多,採用"
            assert P.status("money", (), day(8, 17)) is None                                            # 另一個帳號沒報名

            # 還要幾頭:扣掉小屋裡結束前半小時會長成的;多備 2 頭;拿滿了就停
            pigs = ["可出貨", "01-14 11:20", "01-14 11:40", "01-09 03:00"]
            st = P.status("blue", pigs, day(8, 17))
            assert (st["target"], st["unit"], st["coming"], st["need"], st["left"]) == (80, "頭", 3, 9, 139) and P.line(st) == "出貨 70/80頭,小屋裡還有 3 頭趕得上", st
            assert P.buy("blue", pigs, 5000, day(8, 17)) == ("C", 9, "活動優先(出貨 70/80頭,小屋裡還有 3 頭趕得上)") and P.buy("blue", pigs, 99, day(8, 17)) is None
            assert P.buy("blue", ["可出貨"] * 12, 5000, day(8, 17)) is None
            ship("08T17:30:00", 10)
            assert P.status("blue", [], day(8, 18))["need"] == 0 and P.buy("blue", [], 5000, day(8, 18)) is None and not P.hurry("blue", day(14, 9), day(8, 18))
            B.save("blue", dict(B.load()["blue"], claimed="2027-01-08 12:00"))
            assert P.current("blue", day(15, 9)) is None, "結束後領獎的那幾天不是活動期間"
            # 關掉、這一場不用再衝
            event("出貨")
            P.save("blue", dict(off=True))
            assert P.waiting("blue", day(8, 11, 30)) is None
            P.save("blue", {})
            join()
            assert P.buy("blue", [], 5000, day(9, 9))[:2] == ("C", 82)
            P.save("blue", dict(off=True))
            assert P.buy("blue", [], 5000, day(9, 9)) is None and not P.note("blue", "活動已報名|×1", day(9, 9))
            P.save("blue", dict(done="2027-01-08 12:00"))
            assert P.buy("blue", [], 5000, day(9, 9)) is None and P.note("blue", "活動已報名|×1", day(9, 9)) and P.load("blue")["done"] == "2027-01-08 12:00" and P.status("blue", (), day(9, 9)) is None
            P.save("blue", dict(done="2026-12-18 12:00", event="2026-12-18 12:00", n=112, at="2026-12-24 11:50:00"))      # 上一場的不算
            assert done(day(9, 9)) == 0

            # 快結束了:買不到來得及長大的就照平常;長成的不留著湊 10 次。做完剩不到一天的速度 → 也不留
            left = lambda h: day(14, 12) - dt.timedelta(hours=h)
            assert [g for _, g, _ in P.grades(144)] == ["C", "B", "A"] and [bool(P.buy("blue", [], 5000, left(h))) for h in (30, 9, 4, 3, 2)] == [True, True, True, False, False], [(h, P.grades(h)) for h in (4, 3)]
            assert [P.hurry("blue", left(h), day(8, 13)) for h in (30, 5, 3.9)] == [False, False, True] and not P.hurry("blue", day(8, 14), day(8, 13)) and P.hurry("blue", day(11, 0), day(10, 12))
            grown = lambda t: dict(grown_eta=f"{t:%m-%d %H:%M}")
            os.environ["MUMU_DEV"] = "127.0.0.1:16416"
            assert not feed10.rush(grown(day(14, 9)), day(8, 13)), "賺錢號沒報名"
            os.environ["MUMU_DEV"] = "127.0.0.1:1"
            assert feed10.rush(grown(day(14, 9)), day(8, 13)) and not feed10.rush(grown(day(8, 18)), day(8, 13))
            # 骰子、寶箱越多越好;賓果 70 頭;公斤;官方頁讀不到種類、看板寫公斤 → 當成總體重
            for kind, want in (("骰子", (99, "骰子,已出 0 頭、越多越好")), ("賓果", (72, "賓果 0/70頭")), ("體重", (81, "體重 0/10000kg"))):
                event(kind)
                join()
                st = P.status("blue", [], day(8, 13))
                assert (st["need"], P.line(st)) == want, st
            assert not P.note("blue", "活動已報名|×5", day(8, 13)) and done(day(8, 13)) == 0, "總體重的看板寫公斤,讀到頭數 = 讀錯"
            event(None)
            join()
            assert P.goal(P.current("blue", day(8, 13))) == (80, "頭") and P.note("blue", "活動已報名|384.5kg", day(8, 20)) and P.goal(P.current("blue", day(8, 21))) == (10000, "kg")
            ship("08T21:00:00", 2)
            assert done(day(8, 22)) == 384.5 + 2 * P.KG and P.short("blue", day(8, 22)) == "640.5/10000kg" and P.note("blue", "活動已報名|65l.Okg", day(8, 22)) and done(day(8, 22)) == 651
            assert P.eta("12-31 23:00", day(1, 2)) == dt.datetime(2026, 12, 31, 23) and P.eta("01-02 03:00", dt.datetime(2026, 12, 31, 20)) == day(2, 3)

            # 巡場:期間限定狩獵場 → 當期活動 → 平常的(BLUE 狩獵、賺錢號 A 級);買到一半失敗 → 這輪不再進貨
            order, can, lim, need = [], [9], [None], [2]

            def run_py(c, args, timeout=900):
                if args[0] != "buy.py":
                    return 0, "現況:\n點數 8000\n"
                g, n = args[args.index("--grade") + 1], int(args[args.index("--n") + 1])
                order.append(f"買{g}×{n}")
                return 0, "".join(f"進貨 {g}級 第 {i + 1} 頭 OK\n" for i in range(min(n, can[0]))) + "現況:\n點數 8900\n"
            H.run_py, H.record, H.strategy.get = run_py, lambda *a, **k: None, lambda a: dict(buy_grade="A", reserve_pt=0)
            H.run_hunt = lambda c, o, did, need: (order.append(f"獵{o['field']}"), o.update(rc="0"), (True, 0, True))[2]
            H.test_pick, H.hunt_plan_lines, H.stock_order_lines, hunt_daily.limited_hold, W.due = lambda *a: None, lambda x: [], lambda x: [], lambda *a: None, lambda *a: False
            hunt_daily.backfill, hunt_daily.kept_since = lambda a: [], lambda *a: set()
            hunt_daily.event_option = lambda acc, hunted, own=(): dict(field="限定", btn="EVENT", limited=lim[0]) if lim[0] and not hunted else None
            stock_plan.rank = lambda acc, pt, hunted, own: ([dict(kind="hunt", btn="SPECIAL", field="歐洲", rc="0")], None)
            stock_plan.best_buy = lambda o: dict(grade="C")
            asked = []
            P.buy = lambda acc, pigs, pt, now=None: asked.append((acc, pigs, pt)) or (("C", need[0], "活動優先(出貨 70/80頭)") if need[0] else None)

            def go(money, pen_n):
                order.clear(), asked.clear()
                did, st = [], {"equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00", "放牧場": True, "廣場上限": 6}}
                with contextlib.redirect_stdout(io.StringIO()):
                    H.auto_steps(money, H.cfg(money), "現況:\n  no5 ♂ 豬★1 p6 疫苗✓ (1,2) 不挑食 餵1/1 可餵 預計01-09 03:00\n點數 9000\n", st, pen_n, did, [], auto=True, fed=[])
                return list(order), did
            assert go(False, 4) == (["買C×2", "獵歐洲"], ["活動優先(出貨 70/80頭)", "進貨 C級 ×2(-200pt)"]) and asked == [("blue", ["01-09 03:00"], 9000)], (order, asked)
            assert go(True, 4) == (["買C×2", "買A×1"], ["活動優先(出貨 70/80頭)", "進貨 C級 ×2(-200pt)", "進貨 A級 ×1(-1000pt)"]) and asked[0][:2] == ("money", ["01-09 03:00"]), (order, asked)
            lim[0] = (day(1, 12), day(3, 12), 2026)
            assert go(False, 4)[0] == ["獵限定", "買C×2"] and go(True, 4)[0] == ["獵限定", "買C×2"], order
            lim[0], need[0] = None, 99
            assert go(False, 4)[0] == ["買C×3"] and go(True, 4)[0] == ["買C×3"], order
            can[0] = 1
            assert go(False, 4)[0] == ["買C×3"] and go(True, 4)[0] == ["買C×3"], ("買到一半失敗 → 不再進貨", order)
            can[0], need[0] = 9, 0
            assert go(False, 6) == (["獵歐洲"], []) and go(True, 6)[0] == ["買A×1"], order
            P.buy = lambda *a: 1 / 0
            assert go(False, 6)[0] == ["獵歐洲"] and go(True, 6)[0] == ["買A×1"], "判斷出錯 → 照平常進貨"
        finally:
            for o, k, v in keep:
                setattr(o, k, v)
            os.environ["MUMU_DEV"] = "127.0.0.1:1"
    return "進度、還要幾頭、哪一級、什麼時候停;兩個帳號的進貨"


def t_stamps():
    """集章活動指定的 9 種豬(2027-01-01 使用者:「優先完成當期活動」,兩帳號):名單怎麼讀、還差哪幾種、哪幾頭不餵、去哪抓、什麼時候停;巡場真的照做。"""
    import datetime as dt
    import struct
    import event_board as B, event_dates as E, event_plan as P, event_stamps as S, event_tell as T, hourly as H, hunt_daily, hunt_plan, logfmt, old_pig as O, routine as RT, stock_plan, weekly_goal as W
    day, KEY = lambda *a: dt.datetime(2027, 3, *a), "2027-03-05 12:00"

    # 活動表在記憶體裡的樣子(資料庫的一頁):讀得出集章那幾列;別的表、被蓋掉一半的頁不會當真
    def page(rows, size=1024):
        cells, at = [], size
        pg = bytearray(size)
        for rid, row in rows:
            kinds = [0] + [0 if v is None else 2 if isinstance(v, int) else 13 + 2 * len(v.encode()) for v in row]
            var = lambda n: bytes([n]) if n < 128 else bytes([n >> 7 | 128, n & 127])
            head = b"".join(var(k) for k in kinds)
            body = bytes([len(head) + 1]) + head + b"".join(b"" if v is None else struct.pack(">h", v) if isinstance(v, int) else v.encode() for v in row)
            cell = var(len(body)) + var(rid) + body
            at -= len(cell)
            pg[at:at + len(cell)] = cell
            cells.append(at)
        pg[:8] = b"\x0d\0\0\0" + bytes([len(rows)]) + struct.pack(">H", at) + b"\0"
        pg[8:8 + 2 * len(rows)] = struct.pack(f">{len(rows)}H", *cells)
        return bytes(pg)
    ev = lambda a, b, k, pig: [a, b, "收集印章", k, 190, "http://x/pigeventcnt/270305/", "event_6.png", pig, "20270305_ribbon.png"]
    real = [ev("2027-03-02 04:00:00", "2027-03-05 03:59:59", 0, "0"), ev("2027-03-05 04:00:00", "2027-03-11 03:59:59", 6, "1-3-4-5-16-26-37-46-900"), ev("2027-04-02 04:00:00", "2027-04-08 03:59:59", 1, "73-146-153-580-682-900-1041-1042-1134")]
    mem = b"\x07" * 333 + page(list(enumerate(real, 300))) + page([(5, ["a", "b", "c"])]) + page([(200, ev("2026-03-06 04:00:00", "2026-03-12 03:59:59", 6, "1-2-3-4-5"))])[:700]
    rows = S.leaves(mem)
    assert rows == real and S.cards(rows) == {KEY: [1, 3, 4, 5, 16, 26, 37, 46, 900]} and S.leaves(b"") == [] and S.cards([["x"], ev("2027-03-05 04:00:00", "", 6, None)]) == {}, rows

    pig = lambda no, n, h=3.0, foods=0, grown=False, **k: dict(dict(no=no, bType=n, foods=["雜糧"] * foods, shippable=grown, sick=False, sex="♂", place="0",
                                                                      breed=dict(name=S.name(n), need=about[n]["eat_times"], likes=RT.M.breeds()[n]["foods"], exer=bool(about[n]["isExer"]), price=about[n]["price"],
                                                                                 grown_eta=f"{now[0] + dt.timedelta(hours=h):%m-%d %H:%M}")), **k)
    about, now = S.pigs(), [day(5, 13)]
    LIST, tickets = [1, 2, 3, 5, 16, 26, 37, 46, 900], [30]
    got = set(about) - {10, 89}
    keep = [(o, k, getattr(o, k)) for o, k in ((B, "STATE"), (E, "STATE"), (P, "HERE"), (S, "STATE"), (hunt_plan, "collected"), (hunt_daily, "load"), (hunt_plan, "parents"), (hunt_plan, "plaza_owned"))]
    with tempfile.TemporaryDirectory() as d:
        try:
            B.STATE, E.STATE, P.HERE, S.STATE = os.path.join(d, "b.json"), os.path.join(d, "e.json"), d, os.path.join(d, "s.json")
            hunt_plan.collected, hunt_plan.plaza_owned = (lambda acc: (got, None)), lambda acc: {16}
            hunt_daily.load = lambda f, x=None: dict(tickets=dict(NORMAL=tickets[0])) if f.startswith("hunt_state") else x

            def event(kind="集章"):
                with open(E.STATE, "w", encoding="utf-8") as f:
                    json.dump({"events": {"2027-03-05": dict(E.usual(day(5, 12)), kind=kind, prizes=[])}}, f)
            ship = lambda name, t="05T12:30:00", acc="blue": open(os.path.join(d, "events.jsonl"), "a", encoding="utf-8").write(json.dumps({"t": f"2027-03-{t}", "account": acc, "kind": "ship", "name": name}, ensure_ascii=False) + "\n")
            # 名單:開始前 AHEAD 天起讀;活動開始後 TRIES 次還沒有 → 叫醒 AI 一次;知道了就不再讀
            event()
            assert [bool(S.due(t)) for t in (dt.datetime(2027, 2, 27, 11), dt.datetime(2027, 2, 27, 12), day(11, 11), day(11, 12))] == [False, True, True, False]
            e = S.due(day(5, 9))
            assert [S.failed(e, day(5, 11)) for _ in range(9)] == [None] * 9 and [bool(S.failed(e, day(5, 13))) for _ in range(6)] == [False, False, True, False, False, False]
            event("出貨")
            assert S.due(day(5, 9)) is None
            event()
            B.save("blue", dict(joined=KEY, joined_at="2027-03-05 12:08")), B.save("money", dict(joined=KEY, joined_at="2027-03-05 12:08"))
            assert S.now_on("blue", now[0]) == (None, []) and S.missing("blue", now[0]) == [] and S.option("blue", 9999, (), now[0]) is None and S.buy("blue", (), 9999, now[0]) is None and S.text("blue", now[0]) == "", "名單還不知道 → 只衝頭數"
            nine = lambda kind="集章": T.notice(dict(E.events()[0], src="活動", kind=kind), day(4, 12, 3))[1]
            assert "<b>指定的豬</b> 看小屋看板上的集章卡" in nine()
            S.put(KEY, LIST)
            assert S.due(day(5, 9)) is None and "<b>指定的豬</b> 雜種豬(肉色)、雜種豬(灰色)、" in nine() and "古銅豬、老豬<br>" in nine() and "指定的豬" not in nine("出貨"), nine()

            # 還差哪幾種:報名之後自己出過的才算
            ship("長子", "05T12:07:00"), ship("古銅豬"), ship("戀愛豬", acc="money"), ship("雜種豬(灰色)"), ship("炸豬排")
            assert S.missing("blue", now[0]) == [1, 3, 5, 16, 26, 37, 900] and S.missing("money", now[0]) == [1, 2, 3, 5, 16, 26, 46, 900]
            assert S.text("blue", now[0]) == "指定 2/9 種,還差 雜種豬(肉色)、雜種豬(米色)、雜種豬(白色)、草本豬、長子、戀愛豬、老豬" and P.short("blue", now[0]) == "3/50頭," + S.text("blue", now[0])
            for s in (dict(off=True), dict(done=KEY)):
                P.save("blue", s)
                assert S.missing("blue", now[0]) == [] and S.text("blue", now[0]) == ""
            P.save("blue", {})
            assert S.missing("blue", day(5, 11)) == [] == S.missing("blue", day(11, 12)), "活動開著才算"
            event("出貨")
            assert S.now_on("blue", now[0]) == (None, [])
            event()

            # 雜種豬:同顏色的便宜小豬不餵。大約克夏豬、武士豬、豬豬醫生 肉色;安全豬、杜洛克豬 米色;受傷豬、水桶豬 白色
            left = lambda: S.missing("blue", now[0])
            src = lambda *herd: S.sources("blue", herd, left(), now[0])
            assert src(pig(1, 14), pig(2, 60), pig(3, 148), pig(4, 73)) == {1: 1, 2: 5, 3: 5}, "粉紅沒有要;沒有特別穩的 → 留好幾頭"
            assert src(pig(1, 14), pig(2, 166, h=5)) == {2: 1}, "要吃 3 次的比較穩 → 一頭就好"
            assert src(pig(1, 14), pig(2, 166, h=5, foods=1)) == {1: 1, 2: 1} and src(pig(2, 166, foods=3)) == {} and src(pig(1, 14, foods=1)) == {}, "吃夠了的不行"
            assert src(pig(1, 36), pig(2, 14)) == {1: 1}, "挑食的(只吃紅薯)不會搶雜糧"
            assert src(*(pig(n, 14) for n in range(9))) == dict.fromkeys(range(S.MANY), 1)
            assert src(pig(1, 14), pig(2, 1)) == {}, "已經有一頭雜種豬(肉色)了"
            assert src(pig(1, 16), pig(2, 26), pig(3, 14, sick=True), pig(4, 14, grown=True), pig(5, 14, h=142.6)) == {}, "活動要的、生病的、長成的、來不及的都不拿來養"
            assert src(pig(1, 14, h=142.4)) == {1: 1}
            assert src(pig(1, 89)) == {} and S.sources("money", [pig(1, 89)], [3], now[0]) == {1: 3}, "BLUE 圖鑑沒收過的不拿來養失敗"
            assert all(about[n]["price"] <= S.CHEAP and about[n]["eat_times"] and not about[n]["isExer"] and n not in S.MIX.values() for n in S.donors("money", [1, 2, 3, 4, 5], [])) and not {51, 160} & set(S.donors("money", [1], [51]))

            # 去哪裡抓:只算還差、小屋裡沒有的;雜種豬還沒有著落 → 同顏色的小豬也抓;老豬不用抓
            o = S.option("blue", 9999, {1, 3, 5, 16}, now[0])
            assert o["field"] == "大洋洲" and o["want"] == [26, 37] and (o["kind"], o["ticket"], o["btn"], o["buy"]) == ("hunt", "普通", "NORMAL", True) and "一張券抓到 4" in o["why"], o
            assert {c["pNo"] for c in o["plan"]["candidates"] if c["value"]} == {26, 37} and not o["plan"]["last_keep"] and not any(c["uniq"] for c in o["plan"]["candidates"])
            keeps = lambda color, left, rest=(): hunt_plan.judge(o["plan"], color, 1, "不挑食", False, rest=rest, left=left)[0]
            assert [keeps("粉紅色", 0), keeps("粉紅色", 2), keeps("白色", 0), keeps("白色", 2), keeps("白色", 1, ("白色", "灰色"))] == [True, True, False, False, False], "活動不要的一律放生"
            said_ = "\n".join(H.hunt_plan_lines(o))
            assert "活動要的 1/2" in said_ and "新圖鑑" not in said_ and "白色:不留" in said_, said_
            assert S.option("blue", 9999, {1, 3, 5, 26, 37}, now[0])["want"] == [16], "廣場裡有一頭不算:要出貨才有章"
            o = S.option("blue", 9999, {3, 5, 16, 26, 37}, now[0])
            assert {14, 15, 166} <= set(o["want"]) and not {1, 16, 26} & set(o["want"]) and all(about[n]["color"] == "肉色" for n in o["want"]), o["want"]
            assert S.option("blue", 9999, {1, 3, 5, 16, 26, 37}, now[0]) is None, "只剩老豬"
            assert S.option("blue", 9999, {1, 3, 5, 16}, day(11, 8, 15))["want"] == [26, 37] and S.option("blue", 9999, {1, 3, 5, 16}, day(11, 8, 20)) is None, "來不及長大的不抓"
            tickets[0] = 0
            assert S.option("blue", 499, {1, 3, 5, 16}, now[0]) is None and S.option("blue", 500, {1, 3, 5, 16}, now[0])["buy"]
            tickets[0] = 3
            assert S.option("blue", 499, {1, 3, 5, 16}, now[0])["buy"] is False
            one = lambda **k: [(c["pNo"], c["uniq"]) for c in hunt_plan.build("blue", ticket="普通", **k)["candidates"] if c["value"]]
            only = next(n for n in about if hunt_plan.unique_field(n) == "日本普通")
            assert one(field="大洋洲", owned={26}, want=[26, 37]) == [(37, False)] and one(field="日本", want=[only]) == [(only, False)], "只看還缺的,不管是不是那裡才有"
            for _ in range(S.BAD):
                S.hunted("blue", dict(field="大洋洲", rc="4"), now[0])
            assert S.option("blue", 9999, {1, 3, 5, 16}, now[0])["field"] == "大洋洲", "沒券不是場地的問題"
            for _ in range(S.BAD):
                S.hunted("blue", dict(field="大洋洲", rc="2"), now[0])
            assert S.option("blue", 9999, {1, 3, 5, 16}, now[0])["field"] != "大洋洲" and S.option("money", 9999, {1, 2, 3, 5, 16, 46}, now[0])["field"] == "大洋洲", "進不去 → 換場地"
            assert P.load("blue").get("hunts", 0) == 0 and P.status("blue", (), now[0])["have"] == 3, "記狩獵不能弄丟進度"
            for _ in range(S.HUNTS):
                S.hunted("blue", dict(field="日本", rc="0"), now[0])
            assert S.option("blue", 9999, {1, 3, 5, 16}, now[0]) is None and P.load("blue")["hunts"] == S.HUNTS

            # 頭數夠了:還差 C 級買得到的、或還沒有小豬可以變雜種豬 → 繼續買 C;不然就停
            assert S.buy("blue", {1, 3, 5, 16}, 9999, now[0]) == ("C", 99, f"活動優先(集章,{S.text('blue', now[0])})") and S.buy("blue", {3, 5, 16, 26, 37}, 9999, now[0]) and S.buy("blue", {1, 3, 5, 16, 26, 37}, 9999, now[0]) is None
            assert S.buy("blue", (), 99, now[0]) is None and S.buy("blue", (), 9999, day(11, 10)) is None and S.buy("money", {1, 2, 3, 5, 16, 26}, 9999, now[0]) is None, "古銅豬 C 級幾乎買不到"

            # 老豬:兩個帳號都養,不管以前收集過、出過;結束前變不了的不養;平常賺錢號不養
            O_STATE, O.STATE = O.STATE, os.path.join(d, "o.json")
            try:
                grown = lambda no, n=148, **k: dict(pig(no, n, grown=True), **k) | dict(arrival=f"{now[0] - dt.timedelta(hours=6):%m-%d %H:%M}", breed=dict(pig(no, n)["breed"], lifespan_h=6))
                g = set(about)
                assert O.take(grown(7), now[0], got=g - {900}, usual=False) is None and O.take(grown(7), now[0], got=g - {900}).endswith("(圖鑑 #900),到時再出貨"), "平常只有 BLUE 養"
                O.save(dict(O.load(), pig=None, done="2026-12-27 10:00"))
                assert O.take(grown(7), now[0], got=g) is None and O.take(grown(7), now[0], got=g, usual=False) is None
                assert O.take(grown(7), now[0], got=g, end=now[0] + dt.timedelta(hours=48), usual=False) is None and O.take(grown(8, 16), now[0], got=g, end=day(11, 12), usual=False) is None
                assert O.take(grown(7), now[0], got=g, end=day(11, 12), usual=False) == "預計 03-07 13:00 變老豬(集章活動要的),到時再出貨" and O.load()["pig"]["no"] == 7
                assert O.take(grown(9), now[0], got=g, end=day(11, 12)) is None, "一次一頭"
            finally:
                O.STATE = O_STATE
        finally:
            for o, k, v in keep:
                setattr(o, k, v)

    # 巡場的餵食和出貨(routine.py):不餵的真的不餵、也不會排去養重;牠一直都餓 → 餵便宜的也先看牠在不在旁邊
    keep = [(o, k, getattr(o, k)) for o, k in ((RT, "ship"), (RT, "IS_BLUE"), (RT, "DRY"), (RT, "ACCOUNT"), (RT, "money_keep"), (RT, "collected_money"), (O, "take"), (O, "shipped"), (O, "keeping"), (S, "now_on"), (S, "missing"), (S, "sources"))]
    log = []
    try:
        S.now_on, S.missing = lambda acc, now=None: (dict(end=day(11, 12)), LIST), lambda acc, now=None: [16, 900]
        S.sources = lambda acc, herd, want, now=None: {q["no"]: 1 for q in herd if q["bType"] == 14}
        RT.ship, RT.DRY, O.shipped, O.keeping = (lambda pen, q: log.append(("出", q["no"])) or True), False, lambda q: log.append(("老豬出了", q["no"])), lambda q: None
        O.take = lambda q, got=None, end=None, usual=True: log.append(("養老豬?", q["no"], end and end.day, usual)) or ("預計" if end else None)
        RT.money_keep, RT.collected_money = lambda name, q: "可以配", lambda: {1}
        RT.STAMP.clear(), RT.STARVE.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            herd = [pig(1, 14, can_eat=True, addr=1), pig(2, 26, can_eat=True, addr=2), pig(3, 14, can_eat=True, addr=3)]
            RT.pick_starve(herd, {3})
            assert RT.STARVE == {1: 1}, ("要留著配種的不拿來養失敗", RT.STARVE)
            assert RT.pick_food(herd[0]) is None and RT.pick_food(herd[1]) == "雜糧" and not RT.heavy_ok(herd[0]) and RT.heavy_ok(dict(herd[1], foods=[])) in (True, False)
            pos = {1: (450, 850), 2: (800, 1186)}
            pen, line = types.SimpleNamespace(pos=pos.get), [(0, 0, 2, herd[1], "雜糧")]
            assert RT.rivals(pen, herd[1], "雜糧", herd[:2]) == [1] and RT.next_to_feed(pen, line, herd[:2]) is None
            pos[1] = (100, 1186)
            assert RT.next_to_feed(pen, line, herd[:2]) is line[0]
            RT.STARVE.clear()
            pos[1] = (450, 850)
            assert RT.next_to_feed(pen, line, herd[:2]) is line[0], "平常餵免費的不用看"
            for blue in (False, True):
                RT.IS_BLUE = blue
                RT.STAMP.clear(), log.clear()
                assert RT.ship_or_keep(None, pig(5, 16, grown=True, sex="♀")) and log == [("出", 5)] and RT.stamps() == {900}, ("母豬也直接出貨、不放廣場", log)
                assert RT.ship_or_keep(None, dict(pig(6, 148, grown=True), bType=900)) and log[1:] == [("出", 6), ("老豬出了", 6)] and RT.stamps() == set()
            RT.STAMP.clear(), log.clear()
            RT.IS_BLUE = False
            assert not RT.ship_last(None, pig(7, 148, grown=True)) and log == [("養老豬?", 7, 11, False)], log
            RT.STAMP.clear(), log.clear()
            S.missing = lambda acc, now=None: []
            assert RT.ship_last(None, pig(7, 148, grown=True)) and log == [("出", 7)], ("平常賺錢號不養老豬", log)
            S.now_on = lambda *a: 1 / 0
            RT.STAMP.clear()
            assert RT.stamps() == set() and RT.pick_starve(herd) is None and not RT.STARVE, "活動資料壞了 → 照平常養"
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
        RT.STAMP.clear(), RT.STARVE.clear()
    said = "  no1 ♂ 大約克夏豬/(美國)★1 p14 疫苗✗ (1,2) 不挑食 餵0/1 不餵→雜種豬(肉色) 預計03-05 16:00\n  no2 ♀ 長子★1 p26 疫苗✗ (1,2) 不挑食 餵1/1 可餵 預計03-05 16:00 睡覺中\n"
    assert S.coming(said) == {1, 14, 26} and S.coming("") == set() and [x[4] for x in H.pen_now(said)] == ["03-05 16:00"] * 2 and "不餵→雜種豬(肉色)" in logfmt.pig_row(said.splitlines()[0]) and logfmt.pig_row(said.splitlines()[0]) != said.splitlines()[0]

    # 進貨(hourly.auto_steps):限定狩獵場 → 集章的狩獵(一輪最多 PER_RUN 場)→ 為活動買的 → 平常的
    keep = [(o, k, getattr(o, k)) for o, k in ((H, "run_py"), (H, "record"), (H, "run_hunt"), (H.strategy, "get"), (H, "test_pick"), (H, "hunt_plan_lines"), (H, "stock_order_lines"), (stock_plan, "rank"), (stock_plan, "best_buy"),
                                               (hunt_daily, "event_option"), (hunt_daily, "backfill"), (hunt_daily, "kept_since"), (hunt_daily, "limited_hold"), (W, "due"), (P, "buy"), (S, "option"), (S, "buy"), (S, "hunted"))]
    order, asked, more, rc, kept, lost, lim = [], [], [99], ["0"], [True], [False], [None]
    try:
        def run_py(c, args, timeout=900):
            if args[0] != "buy.py":
                return 0, "現況:\n點數 8000\n"
            g, n = args[args.index("--grade") + 1], int(args[args.index("--n") + 1])
            order.append(f"買{g}×{n}")
            return 0, "".join(f"進貨 {g}級 第 {i + 1} 頭 OK\n" for i in range(n)) + "現況:\n點數 8900\n"

        def run_hunt(c, o, did, need):
            order.append(f"獵{o['field']}")
            o["rc"] = rc[0] if o["field"] == "集章" else "0"
            if lost[0]:
                need.append("狩獵後回不到豬豬小屋")
            return o["rc"] == "0" and kept[0], 500 if o["field"] == "集章" else 0, o["rc"] == "0"

        def option(acc, pt, have=(), now=None):
            asked.append((acc, sorted(have), pt))
            if more[0]:
                more[0] -= 1
                return dict(field="集章", btn="NORMAL")
        H.run_py, H.record, H.run_hunt, H.strategy.get = run_py, lambda *a, **k: None, run_hunt, lambda a: dict(buy_grade="A", reserve_pt=0)
        H.test_pick, H.hunt_plan_lines, H.stock_order_lines, hunt_daily.limited_hold, W.due = lambda *a: None, lambda x: [], lambda x: [], lambda *a: None, lambda *a: False
        hunt_daily.backfill, hunt_daily.kept_since = lambda a: [], lambda a, t: {26} if any("集章" in x for x in order) else set()
        hunt_daily.event_option = lambda acc, hunted, own=(): dict(field="限定", btn="EVENT", limited=lim[0]) if lim[0] and not hunted else None
        stock_plan.rank = lambda acc, pt, hunted, own: ([dict(kind="hunt", btn="SPECIAL", field="歐洲", rc="0")] if len(hunted) < 3 else [dict(kind="buy", grade="B", price=500)], None)
        stock_plan.best_buy = lambda o: dict(grade="B")
        P.buy, S.option, S.buy, S.hunted = (lambda *a: None), option, (lambda *a: ("C", 1, "活動優先(集章)")), lambda acc, o: order.append(f"記{acc}{o['rc']}")

        def go(money, pen_n, n=99):
            more[0] = n
            order.clear(), asked.clear()
            did, need, st = [], [], {"equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00", "放牧場": True, "廣場上限": 6}}
            with contextlib.redirect_stdout(io.StringIO()):
                pt, n_ = H.auto_steps(money, H.cfg(money), "現況:\n" + said + "點數 9000\n", st, pen_n, did, need, auto=True, fed=[])
            return [x for x in order if not x.startswith("記")], n_
        for money, rest in ((False, "買B×2"), (True, "買A×2")):
            acc = "money" if money else "blue"
            assert go(money, 1) == (["獵集章"] * 3 + ["買C×1", rest], 7), order
            assert asked[0] == (acc, [1, 14, 26], 9000) and len(asked) == 3 and asked[1][2] == 8500 and order.count(f"記{acc}0") == 3, ("小屋裡有的(含要變成的)不再抓;買券的錢扣掉", asked)
            assert go(money, 1, 1)[0][:2] == ["獵集章", "買C×1"] and len(asked) == 2
            kept[0] = False
            assert go(money, 4)[0][:4] == ["獵集章"] * 3 + ["買C×1"], ("沒抓到 → 最多再打兩場,空位照樣補", order)
            kept[0], rc[0] = True, "2"
            assert go(money, 4)[0][:2] == ["獵集章", "買C×1"] and order.count("獵集章") == 1 and ("獵歐洲" in order) == (not money), ("進不去 → 這輪不再試;平常的狩獵照打", order)
            rc[0], lost[0] = "0", True
            assert go(money, 4)[0] == ["獵集章"], ("回不到小屋 → 不再碰", order)
            lost[0], lim[0] = False, (day(1, 12), day(3, 12), 2027)
            assert go(money, 5)[0] == ["獵限定", "獵集章"], order
            lim[0] = None
            assert go(money, 7)[0] == [] and go(money, 6, 0)[0] == ["買C×1"]
        S.option = lambda *a: 1 / 0
        assert go(False, 6)[0] == ["獵歐洲"] and go(True, 6)[0] == ["買A×1"], ("判斷出錯 → 照平常", order)
        H.run_hunt, args = keep[2][2], []
        H.run_py = lambda c, a, timeout=900: args.append(a) or (0, "RESULT=0 留 #26 長子\n")
        with contextlib.redirect_stdout(io.StringIO()):
            H.run_hunt(H.cfg(True), dict(field="大洋洲", ticket="普通", btn="NORMAL", buy=True, want=[26, 37]), [], [])
        assert args[-1][:4] == ["hunt_auto.py", "money", "大洋洲", "普通"] and args[-1][-2:] == ["--want", "26,37"] and "--buy-normal" in args[-1], args
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
    return "名單、還差哪幾種、不餵的、去哪抓、老豬;兩個帳號的出貨、餵食、進貨"


def t_evrun():
    """活動接進巡場(2027-01-01):出貨前先報名;快開始的等一下;看板關不掉、兩次沒成 → 重開遊戲;結束前多叫一輪巡場。"""
    import contextlib
    import datetime as dt
    import event_board as B, event_dates as E, event_plan, game_guard, gamelock, hourly as H
    day = lambda *a: dt.datetime(2027, *a)
    cwd, env, S = os.getcwd(), os.environ.get("MUMU_DEV"), load_sweeper()
    log, outs, back, left, hot = [], [], [(True, "好")], [0], [True]
    patch = [(E, "refresh", lambda: log.append("日期") or ["下一場活動"]), (B, "opening", lambda: left[0]), (B, "urgent", lambda s: hot[0]), (B, "stuck", lambda s: None), (B, "STATE", "沒有.json"),
             (H, "run_py", lambda c, a, timeout=900: log.append(" ".join(a)) or (0, outs.pop(0) if outs else "")), (H, "time", types.SimpleNamespace(sleep=lambda s: log.append(f"等{s:.0f}"))),
             (game_guard, "refresh", lambda m, t: log.append("重開") or back[0])]
    keep = [(o, k, getattr(o, k)) for o, k, _ in patch] + [(S, k, getattr(S, k)) for k in ("subprocess", "LOCK", "log")] + [(B, "closing", B.closing)]
    try:
        for o, k, v in patch:
            setattr(o, k, v)

        def first(money=False, *said):
            log.clear()
            outs[:] = said
            with contextlib.redirect_stdout(io.StringIO()):
                return H.event_first(money, H.cfg(money))
        assert first(True, "自動:報名活動(體重)\n") == (["下一場活動", "報名活動(體重)"], []) and log == ["日期", "event_board.py money --in-lock"], log
        hot[0], left[0] = False, 140
        assert first() == (["下一場活動"], []) and log == ["日期", "等140"], log
        hot[0], left[0] = True, 0
        assert first(False, "需要AI:活動看板失敗:回不到豬豬小屋(看板的視窗關不掉)\n")[1] == [] and log[1:] == ["event_board.py --in-lock", "重開"], log      # 關不掉 → 重開就好,不叫 AI
        back[0] = (False, "超時")
        assert len(first(False, "需要AI:活動看板失敗:回不到豬豬小屋(看板的視窗關不掉)\n")[1]) == 2
        back[0] = (True, "好")
        B.stuck = lambda s: day(1, 8, 12)
        assert first(False, "活動報名沒成功(第 2 次)\n", "自動:報名活動(體重)\n") == (["下一場活動", "報名活動(體重)"], []) and log[1:] == ["event_board.py --in-lock", "重開", "event_board.py --in-lock"], log
        back[0] = None                              # 活動開始後才開的遊戲 → 不重開
        assert first(False, "活動報名沒成功(第 2 次)\n") == (["下一場活動"], []) and log[1:] == ["event_board.py --in-lock", "重開"], log
        E.refresh = lambda: 1 / 0
        assert first(False, "自動:報名活動(體重)\n") == (["報名活動(體重)"], []), "日期讀不到,照記過的報名"
        B.urgent = lambda s: 1 / 0
        assert first() == ([], []), "看板出錯也不能擋住巡場"

        # 出貨前先報名(真的 start(),假的小屋那一步)
        order = []
        said = "出貨 豬 no5 OK(+1200pt)\n看板 活動已報名|×45\n"
        more = [(H, "HERE", None), (H, "event_first", lambda m, c: order.append("報名") or (["報名活動"], ["報名要看一下"])), (H, "run_routine", lambda c, stay=0: order.append("出貨") or (2, said, "")),
                (H, "time", time), (game_guard, "ensure", lambda m: dict(msgs=[], done=None, fail=None)), (H, "record", lambda a, k, n, h, **x: order.append(f"記{k}{n[0]}")),
                (event_plan, "note", lambda a, t: order.append(f"看板 {a} {t}") or 1 / 0)]
        keep += [(o, k, getattr(o, k)) for o, k, _ in more if k != "time"]
        with tempfile.TemporaryDirectory() as d:
            more[0] = (H, "HERE", d)
            for o, k, v in more:
                setattr(o, k, v)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    r = H.start(False, auto=True)
            finally:
                os.chdir(cwd)
            assert order == ["報名", "出貨", "記ship豬", "看板 blue 活動已報名|×45"] and r["mode"] == "STOP" and "報名活動;出貨 豬;" in r["log"] and r["need_ai"] == ["routine 失敗(代碼 2)", "報名要看一下"], (order, r)

            # 結束前約 20 分鐘多叫一輪:一場一次;遊戲有人在用、沒叫成 → 下次再叫
            B.STATE, S.LOCK, ran, code = os.path.join(d, "b.json"), os.path.join(d, "busy.lock"), [], [1]
            S.log, S.subprocess, B.closing = (lambda m: None), types.SimpleNamespace(run=lambda a, **k: ran.append(a) or types.SimpleNamespace(returncode=code[0])), lambda now: day(1, 14, 12)
            assert not S.last_round(day(1, 14, 11, 37)) and not S.last_round(day(1, 14, 11, 49)) and ran == []
            gamelock.take(S.LOCK, "自動巡場(自動)")
            assert not S.last_round(day(1, 14, 11, 39)) and ran == []
            gamelock.drop(S.LOCK, "自動巡場(自動)")
            assert not S.last_round(day(1, 14, 11, 40)) and len(ran) == 1                # 沒叫成 → 不記
            code[0] = 0
            assert S.last_round(day(1, 14, 11, 44)) and not S.last_round(day(1, 14, 11, 47)) and ran[-1] == ["schtasks", "/run", "/tn", "養豬場 BLUE 自動巡場"] and len(ran) == 2, ran
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
        os.environ.pop("MUMU_DEV", None) if env is None else os.environ.__setitem__("MUMU_DEV", env)
    return "先報名再出貨、重開、最後一輪"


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


def t_medal():
    """拍賣提醒的小章:只餵最低次數,98% 以上拿得到才列(2026-12-29 使用者要求);大的照舊看 41kg。"""
    import datetime as dt
    import auction_weight as W
    import medal_odds as O
    F = O.site()
    # 雜種豬不用餵;紅薯一次最多 +2.4kg(2.3 以下 98%);兩種飼料的兩種都要吃到;有體重條件的(#7 要 160kg 以上)不能太輕
    assert [O.chance(1, kg)[0] for kg in (25.9, 26.0)] == [100, 0]
    assert [round(O.chance(36, kg)[0], 6) for kg in (23.5, 23.6, 23.7)] == [100, 98, 96]
    assert sorted(O.meals(12)) == ["紅薯", "素食MIX", "素食MIX"] and O.meals(85) == ["雜糧", "玉米"] and len(O.meals(590)) == 9
    assert O.chance(7, 25)[0] == 0 < O.chance(7, 45)[0] and O.chance(1222, 20) == (None, None) and O.chance(803, 20) == (None, None)
    assert all(sum(O.gains(O.meals(no)).values()) == 100 ** len(O.meals(no)) for no in F)
    assert O.big_text(71, 41.4) == "大章要養到 187kg 以上(還要增重 47.6kg),大約餵松露 21 次"
    assert O.big_meals(85, 20) == ["雜糧"] + ["玉米"] * 13 and O.big_meals(7, 1) == ["橡子"] * 10
    assert O.big_text(1222, 42) == "沒有大章標準" == O.big_text(803, 42)
    # 沒標準的不列;23kg 以下不一定列、24kg 以上不一定不列;已有章、沒登錄的照樣標出來;大小都符合的各列一次
    soon = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=40)).strftime("%Y-%m-%d %H:%M:%S")
    rec = lambda n, no, kg: dict(no=str(n), owner="9", oname="賣家", limit=soon, weight=kg - 22, price=100, bidcount=0, rare=1, food="0", sex="0", bType=no)
    kept = W.load
    W.load = lambda path: dict(miss=[36], s=[2], l=[8]) if path == W.MINE else kept(path)
    try:
        rows = W.pick([rec(1, 1, 25.9), rec(2, 85, 21.5), rec(3, 1222, 20), rec(4, 36, 23.6), rec(5, 2, 25), rec(6, 14, 41.0), rec(7, 14, 41.1), rec(8, 8, 45), rec(9, 410, 24.0)], 98, 41)
        got = {x["key"]: (x["size"], x["own"], x["medal"]) for x in rows}
        assert got == {"9-1-小": ("小", True, False), "9-4-小": ("小", False, False), "9-5-小": ("小", True, True), "9-7": ("大", True, False), "9-8": ("大", True, True),
                       "9-9-小": ("小", True, False)}, got
        title, body = W.report([x for x in rows if x["own"] and not x["medal"]], types.SimpleNamespace(chance=98, high=41))
    finally:
        W.load = kept
    assert "小豬 2 隻、大豬 1 隻" in title and "小章機會 98% 以上" in body and "大於 41kg" in body and body.count("🏅") == 3 and "大章要養到" in body and "不用餵,機會 100%" in body
    assert "沒資料" not in body and "灰姑娘豬" in body, "較舊的活動豬也要有名字"
    return f"{sum(bool(p['small']) for p in F.values())} 種有小章標準;名單、文字、大小都對"


def t_feed():
    """餵食迴圈(假的小屋和時鐘,跑真正的 routine._main):快餓的豬等不等、餓著在睡的先叫醒、等完回不到小屋。"""
    import contextlib, io
    import numpy as np
    import hourly as H
    import routine as RT
    C, R = RT.C, RT.R

    def run(pigs, *argv, home=True, wakeable=True, user=False, slow=120, heavy=(), at={}):
        """pigs:{no: (幾分鐘後餓, 在睡?)} → 餵了誰(照順序)、第幾分鐘結束、切頁幾次、代碼、輸出。user:等豬時使用者切到別頁。
        at:{no: 位置,或「過幾秒 → 位置」},沒寫的站得很開。"""
        clk, iv = [1.8e9], 47
        last, asleep, fed, wakes = {n: clk[0] + (d - iv) * 60 for n, (d, _) in pigs.items()}, {n for n, (_, z) in pigs.items() if z}, [], []

        class Pen:
            def pos(self, n):
                p = at.get(n, (-430 + 180 * n, 1186))
                return p(clk[0] - 1.8e9) if callable(p) else p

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
        patch = [(RT, "Pen", Pen), (RT, "layout_ok", lambda pen: True), (RT, "to_pen", to_pen), (RT, "feed", feed), (RT, "wake_pen", wake), (RT, "time", fake), (RT, "DRY", False),
                 (RT, "load_state", dict), (RT, "IS_BLUE", False), (RT, "shot", lambda: np.zeros((1600, 900, 3), np.uint8)), (R, "owned", lambda: False),
                 (R, "ranch_pigs", list), (C, "subprocess", types.SimpleNamespace(run=lambda *a, **k: None)), (RT, "user_here", lambda img: user),
                 (RT, "weight_food", lambda q: "玉米" if q["no"] in heavy else None), (RT, "pick_boar", lambda qs: boars.append([q["no"] for q in qs])),
                 (sys, "argv", ["routine.py", *argv])]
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

    backs, boars = [], []                                                                         # 回小屋幾次(會動到畫面)、挑精英 ♂ 時看的豬
    real = {1: (4, 0), 2: (6, 0), 3: (6, 0), 4: (8, 0), 5: (9, 0), 6: (11, 0), 7: (47, 0)}        # BLUE 2026-12-28 22:57 那輪的實況
    assert run(real)[:2] == ([], 0) and run({1: (2, 0)})[0] == [1]                                # 手動/AI 跑:只等 3 分鐘內的
    assert run({1: (-5, 0), 2: (-5, 0), 3: (-5, 0)}, heavy=[3])[0] == [3, 1, 2]                    # 要增重的先餵,免得先搶別頭的雜糧
    assert boars[-1] == [1, 2, 3], boars                                                          # 餵之前先挑好要留哪頭精英 ♂
    three, far = {n: (-5, 0) for n in (1, 2, 3)}, (800, 1186)
    assert run(three, heavy=[3], at={1: (450, 850)})[0] == [1, 3, 2]                               # 1 站在飼料的落點:先餵牠免費的,飽了就不會搶 3 的
    assert run(three, heavy=[3], at={1: (720, 1186), 3: far})[0] == [2, 3, 1]                      # 1 站在 3 旁邊:先餵別頭,再等
    assert run({1: (-5, 1), 2: (-5, 0), 3: (-5, 0)}, heavy=[3], at={1: (450, 850)})[0][0] == 3     # 睡著的不會搶
    assert run({1: (30, 0), 2: (-5, 0), 3: (-5, 0)}, heavy=[3], at={1: (450, 850)})[0][0] == 3     # 還沒餓的也不會
    fed, end, *_ = run(three, heavy=[3], at={1: (450, 850), 3: lambda t: (520, 900) if t < 22 else far})
    assert fed == [2, 1, 3], fed                                                                  # 兩頭擠在落點:先餵站得遠的,3 走開後先餵 1
    fed, end, *_ = run(three, heavy=[3], at={1: (450, 850), 3: (520, 900), 2: (400, 820)})
    assert sorted(fed) == [1, 2, 3] and fed[0] == 3 and 6.9 < end < 7.6, (fed, end)                # 一直不走開:等 1 分鐘就照原本的順序,不會卡住
    assert run(three, at={1: (450, 850), 2: (460, 850), 3: (440, 850)})[1] == 6                    # 都吃免費的:不用等
    pig = lambda no, *likes, b=1: dict(no=no, addr=no, bType=b, sick=False, shippable=False, can_eat=True, asleep=False, breed=dict(name="豬", likes=list(likes) or ["不挑食"]))
    pos, dear, acorn, keep = {1: far, 2: (450, 850)}, pig(1, "高級MIX", b=9), pig(1, "橡子", b=7), RT.weight_food
    pen, thief = types.SimpleNamespace(pos=pos.get), lambda *likes: RT.rivals(pen, dear, "高級MIX", [dear, pig(2, *likes)])
    try:
        RT.weight_food = lambda q: None
        assert (thief(), thief("高級MIX", "松露"), thief("紅薯")) == ([2], [2], [])                  # 挑食的只搶自己吃的那幾種
        pos[1] = (-380, 700)
        assert thief() == [] and pos.update({2: (0, 850)}) is None and thief() == [2]              # 在左頁:落點是左頁的中間
        line = [(-2, 1, 1, acorn, "橡子"), (0, 0, 2, pig(2), "雜糧")]
        assert RT.next_to_feed(pen, line, [acorn, line[1][3]]) is line[0]                          # 只能吃橡子的那種還是最先餵
        assert RT.where(types.SimpleNamespace(), dict(addr=1, x=5, y=6)) == (5, 6)                 # 讀不到位置 → 用剛掃描到的
    finally:
        RT.weight_food = keep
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
        pen = types.SimpleNamespace(p=1, pos=pos, asleep=lambda a: False, addr_of=lambda *a: scanned(7), mates=lambda a: [], sprite_addrs=lambda: scanned([(7, ""), (8, "")]),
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
    import breed, event_board, event_stamps, game_guard, hourly as H, routine as RT
    C, seen = RT.C, []
    keep = [(o, k, getattr(o, k)) for o, k in ((C, "pen_tab"), (C, "popup"), (breed, "born"), (game_guard, "in_front"), (game_guard, "on_title"), (game_guard, "ensure"),
                                               (H, "HERE"), (H, "run_py"), (H, "run_routine"), (H, "event_first"), (event_board, "due"), (event_board, "limited"), (event_stamps, "due"))]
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
                event_board.limited, H.event_first = (lambda now=None: None), (lambda m, c: ([], []))          # 測試那天剛好有期間限定狩獵場時,賺錢號會先去狩獵
                H.run_py = lambda c, a, timeout=900: seen.append(a[0]) or (0, "自動:集章活動指定的 9 種\n" if a == ["event_stamps.py", "money", "--read"] else "")
                for money, ask in ((True, True), (False, True), (True, False)):                                # ask:集章的名單還不知道 → 賺錢號那輪最後去讀
                    event_stamps.due = lambda now=None: {"kind": "集章"} if ask else None
                    st = os.path.join(d, H.cfg(money)["state"])
                    for user in (True, False):
                        json.dump({"pt": 9000, "equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00"}}, open(st, "w", encoding="utf-8"))
                        seen.clear()
                        H.run_routine = lambda c, stay=0: (0, base % (("使用者在用遊戲(…)\n", "讀不出(使用者在用)") if user else ("", "9000")), "")
                        with contextlib.redirect_stdout(io.StringIO()):
                            r = H.start(money, auto=True)
                        assert ("event_stamps.py" in seen, "集章活動指定的 9 種" in r["did"]) == (money and ask and not user,) * 2, (money, user, seen, r["did"])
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
    """上圖鑑網站(2026-12-29 併成傳一次):page 把兩頁改好、列要傳的圖;確認後本機跟著換、不再列;中途又重裁的下次再列;版本對不上就以網站為準。"""
    import contextlib, io, shutil, tempfile
    import cv2
    import numpy as np
    import event_new as E
    import event_pigs
    names = ("IMG", "PICS", "STATE", "SITE_HTML", "SITE_V3", "SHIPPED", "WEB", "OUT")
    keep = {k: getattr(E, k) for k in names}
    read = lambda p: open(p, encoding="utf-8", newline="").read()

    def write(p, t):
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(t)

    def crop(n, v):
        cv2.imencode(".png", np.full((40, 30, 4), v, np.uint8))[1].tofile(os.path.join(E.IMG, f"{n}.png"))

    def say(fn, *a):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            fn(*a)
        return out.getvalue()

    def page():
        got = json.loads(re.search(r"^SITE_PUBLISH=(.*)$", say(E.cmd_page), re.M)[1])
        assert not got or (got["base_version"], got["shared_live"]) == ("v1", "public"), got
        return [x["as"] for x in got.get("files", [])]
    with tempfile.TemporaryDirectory() as d:
        try:
            for k, f in zip(names, ("img", "pics.json", "st.json", "index.html", "v3.html", "shipped.json", "web.json", "out")):
                setattr(E, k, os.path.join(d, f))
            os.mkdir(E.IMG)
            event_pigs._cache.pop("rows", None)
            shutil.copy(keep["SITE_HTML"], E.SITE_HTML)
            v3 = re.sub(r"const piglets=\{[^}]*\}", "const piglets={30:708,77:712,632:720}", read(keep["SITE_V3"]))
            v3 = re.sub(r"const pictures=new Set\(\[[\d, ]+\]", "const pictures=new Set([1, 30]", v3)
            write(E.SITE_V3, v3)
            say(E.cmd_sync, [E.SITE_HTML, E.SITE_V3, "v1"])
            for n in (30, 77, 9999):                          # 9999 不在網站清單上
                crop(n, n % 200)
            assert page() == ["v3.html", "img/30.png", "img/77.png"], page()
            assert read(E.SITE_V3) == v3, "還沒傳好,本機不能先改"
            crop(30, 99)                                      # 傳到一半又重裁
            say(E.cmd_paged, "v1")
            assert "const piglets={632:720}" in read(E.SITE_V3) and "const pictures=new Set([77, 1, 30])" in read(E.SITE_V3)
            assert page() == ["img/30.png"] and "圖 1 張" in say(E.cmd_paged, "v1") and page() == [] and "沒有等著" in say(E.cmd_paged, "v1")
            # 新豬:還沒有圖 → 先不登;有圖 → 兩頁和圖一次傳;之後資料變多 → 再補一次;網站本來就有的豬只換圖
            E._save(E.SHIPPED, {"blue": [1186, 1997]})
            e = {"game": {"name": "測試豬", "rare": 3, "foods": [], "graze": False, "hours": 8.0}, "color": "米色"}
            E._save(E.STATE, {"1997": e})
            assert page() == [] and E.missing("blue") == [1186, 1997]
            crop(1997, 50), crop(1186, 60)
            assert page() == ["index.html", "v3.html", "img/1186.png", "img/1997.png"], page()
            say(E.cmd_paged, "v1")
            assert E.on_page(1997) and E.on_page(1997, E.SITE_V3) and not E.missing("blue") and page() == [] and E.collected("ai") == [(1186, None), (1997, None)]
            E._save(E.WEB, [dict(pNo=1997, name="改名豬", rare=3, color="米色", foods_zh=["紅薯"], eat_times=3, isExer=0, lifespan=8.0, price=3000, place=[98], source="table",
                                 more=dict(gap=0, medal=[], low=2500, hint="挑食", since=""))])
            event_pigs._cache.pop("rows", None)
            assert page() == ["index.html", "v3.html"] and '{"n":"測試豬","s":3,"t":8,"f":"紅薯","g":false,"c":3,' in read(os.path.join(E.OUT, "index.html")), "登上之後不改名"
            say(E.cmd_paged, "v1")
            assert page() == []
            # 只有一頁有牠 → 另一頁自己補上
            both = read(E.SITE_V3)
            write(E.SITE_V3, E.change(both, "D", lambda v: v["p"].remove(next(p for p in v["p"] if p["no"] == 1186))))
            assert not E.on_page(1186, E.SITE_V3) and page() == ["v3.html"] and '"no":1186}' in read(os.path.join(E.OUT, "v3.html"))
            write(E.SITE_V3, both)
            # 線上被改過:以網站為準;抓錯檔、只有一頁都不收
            mine = read(E.SITE_HTML)
            write(os.path.join(d, "live.html"), mine.replace("測試豬", "線上改的豬"))
            write(os.path.join(d, "half.html"), mine[:9000])
            say(E.cmd_sync, [os.path.join(d, "half.html"), E.SITE_V3, "v2"])
            assert read(E.SITE_HTML) == mine and E._load(E.PICS, {})["version"] == "v1"
            say(E.cmd_sync, [os.path.join(d, "live.html"), E.SITE_V3, "v2"])
            assert "線上改的豬" in read(E.SITE_HTML) and E._load(E.PICS, {})["version"] == "v2"
        finally:
            event_pigs._cache.pop("rows", None)
            for k, v in keep.items():
                setattr(E, k, v)
    return "一次傳完、確認後不再列、線上改過以網站為準"


def t_codex():
    """遊戲的 Event 圖鑑(2026-12-29 併進 codex_medal.py):認得出是哪一隻、前面的格子不開、灰色剪影跳過、順便裁圖;名字認錯、完全沒資料的也對得到。"""
    import tempfile
    import numpy as np
    import codex_medal as K
    import event_new as E
    pig = lambda name, rare, hours: dict(name=name, rare=rare, lifespan=hours)
    known = {1: pig("紅茶豬", 4, 10), 2: pig("咖啡豬", 4, 10), 3: pig("珍豬奶茶", 3, 14), 4: pig("豬花", 3, 14), 5: pig("地獄三頭豬", 4, 24), 7: pig("漢堡豬", 3, 10)}
    seen = lambda name, rare, hours: dict(name=name, rare=rare, hours=float(hours), foods=[], graze=False)
    # 圖鑑裡的格子(None = 系統圖的灰色剪影);6 = 完全沒有資料的新豬
    book = [seen("紅茶豬", 4, 10), None, seen("咖啡豬", 4, 10), seen("珍豬奶茶", 3, 14), None, seen("豬花", 3, 14), None, seen("地獄豬", 4, 24), seen("白豬", 3, 12), seen("氵堡", 3, 10)]
    at, opened, log = [0], [], []
    screen = np.zeros((1600, 900, 3), np.uint8)
    screen[320, 450] = (20, 20, 200)

    def turn(shot, tap, tries=3):
        if (at[0] + 1) * 6 >= len(book):
            return False
        at[0] += 1
        return True
    C = types.SimpleNamespace(DEVICE="127.0.0.1:16384", goto_tab=lambda t: screen, screen=lambda: screen)
    S = types.SimpleNamespace(TAB_Y=0, NEXT_PAGE=(0, 0), swipe=lambda *a: None, tap=lambda *a: None, turn_page=turn, crop_slot=lambda img, s: at[0] * 6 + s - 1,
                              looks_collected=lambda c: c < len(book) and book[c] is not None)
    keep = {k: getattr(E, k) for k in ("known", "ocr", "parse_detail", "keep", "cell_xy", "IMG")}

    def go(want, shipped, pics=()):
        at[0] = 0
        opened.clear(), log.clear()
        read, bad = [], []

        def read_open(xy, no, name, who):
            opened.append(xy)
            got = who(xy)
            if got:
                read.append(got[0])
            return screen
        with tempfile.TemporaryDirectory() as d:
            E.IMG = d
            for n in pics:
                open(os.path.join(d, f"{n}.png"), "w").close()
            K.read_events(C, S, want, shipped, read_open, lambda img, no, name: read.append(no), bad)
        return sorted(read), sorted(log), list(opened), bad
    try:
        E.known, E.ocr, E.parse_detail = (lambda: known), (lambda img, f: None), (lambda img, _: book[img])
        E.cell_xy = lambda k: at[0] * 6 + k
        E.keep = lambda n, d, pic, img: log.append((n, pic, img)) or True
        every = [1, 2, 3, 4, 5, 6, 7]
        assert go({1, 4}, every, pics=(4,)) == ([1, 4], [(1, 0, 0)], [0, 3, 5], []), "已經有圖的只讀獎章"
        assert go({5}, every) == ([5], [(5, 7, 7)], [5, 7], []), "第 5 隻不會在第 5 格前面 → 前面的不開"
        assert go({7}, every) == ([7], [(7, 9, 9)], [7, 8, 9], []), "名字認錯:星數、時數一樣的就是牠"
        assert go({6, 7}, every) == ([6, 7], [(6, 8, 8), (7, 9, 9)], [5, 7, 8, 9], []), "完全沒資料的 → 剩下的那一格"
        assert go({9}, every + [9])[3] == ["#9 在活動圖鑑對不到"], "圖鑑裡沒有的要說,不能亂配"
    finally:
        for k, v in keep.items():
            setattr(E, k, v)

    # 裁圖:寬的豬超出格子也要整隻,而且不能跑進隔壁那張;上一排的豬腳、右邊的翻頁箭頭不要;空格 = 空的
    import codex_sync as R
    img = np.full((1600, 900, 3), (217, 243, 250), np.uint8)
    for (y0, y1, x0, x1), c in (((560, 640, 480, 700), (90, 160, 120)), ((634, 864, 138, 428), (40, 90, 200)), ((650, 864, 457, 805), (150, 140, 140)), ((715, 829, 812, 870), (60, 190, 240))):
        R.cv2.ellipse(img, ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, c, -1)
        R.cv2.ellipse(img, ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 4, (y1 - y0) // 4), 0, 0, 360, (20, 30, 40), -1)
    a, b, c = (R.crop_slot(img, s) for s in (3, 4, 5))
    assert a.shape[:2] == (231, 291) and b.shape[:2] == (215, 349) and not (c[:, :, 3] > 0).any(), (a.shape, b.shape)
    assert R.looks_collected(a) and R.looks_collected(b) and not R.looks_collected(c) and not R.covered(a)

    # 裁好的記下來:BLUE 記在巡場的狀態檔(別的欄位不動)、賺錢號另外記,待辦清掉
    names = {k: getattr(R, k) for k in ("STATE", "MONEY_DONE", "MONEY_PENDING")}
    with tempfile.TemporaryDirectory() as d:
        try:
            for k in names:
                setattr(R, k, os.path.join(d, k + ".json"))
            R.note_done(False, {5})
            assert not os.path.exists(R.STATE), "狀態檔讀不到 → 不能寫一份空的蓋掉"
            json.dump(dict(pt=123, codex_img=[7, 3]), open(R.STATE, "w", encoding="utf-8"))
            json.dump([3, 9], open(R.MONEY_PENDING, "w", encoding="utf-8"))
            R.note_done(False, {3, 5}), R.note_done(True, {3, 4})
            got = json.load(open(R.STATE, encoding="utf-8"))
            assert (got["pt"], got["codex_img"]) == (123, [7, 3, 5]) and R.money_done() == {3, 4} and json.load(open(R.MONEY_PENDING, encoding="utf-8")) == [9], got
        finally:
            for k, v in names.items():
                setattr(R, k, v)
    return "認豬、跳過不用開的格子、整隻裁下來、對不到的不亂配"


def t_pull():
    """使用者的進度從資料庫讀回來:新的才蓋、讀不到或較舊就沿用、連線字串不會印出來;兩頁網站的存檔程式一樣。"""
    import contextlib, io, tempfile, urllib.error
    import codex_web_sync as W
    keep, mine, ret = (W.READER, W.J, W.save_mine, W.urllib.request.urlopen, W.time), [], {}

    def urlopen(req, timeout=0):
        if isinstance(ret["v"], Exception):
            raise ret["v"]
        return io.BytesIO(json.dumps(dict(rows=ret["v"])).encode())
    with tempfile.TemporaryDirectory() as d:
        try:
            W.READER = os.path.join(d, "r.txt")
            assert "沒有資料庫的連線檔" in W.pull()
            open(W.READER, "w", encoding="utf-8").write("亂貼的 祕密")
            assert "格式不對" in W.pull() and "祕密" not in W.pull()
            open(W.READER, "w").write("postgresql://u:secret@h.example/neondb")
            W.J, W.save_mine, W.urllib.request.urlopen = (lambda n, x: dict(ms=100)), mine.append, urlopen
            W.time = types.SimpleNamespace(sleep=lambda s: None)
            doc = lambda ms: dict(got={"撲滿": True}, st={"撲滿": [1, 5]}, md={"撲滿": [1, 0, ms]})
            for v in (urllib.error.URLError("secret"), TimeoutError("secret"), [], [dict(data=dict(x=1))], [dict(data=doc(99))]):
                ret["v"] = v
                assert "沿用" in (s := W.pull()) and "secret" not in s and not mine, s
            for v in (doc(100), json.dumps(doc(101))):
                ret["v"] = [dict(data=v)]
                assert "已從資料庫更新" in W.pull()
            assert [W.newest(x) for x in mine] == [100, 101] and W.newest(dict(got={})) == 0
        finally:
            W.READER, W.J, W.save_mine, W.urllib.request.urlopen, W.time = keep
    a, b = (re.search(r"^const CPID=.*?^ cpBusy=false.*?$", open(os.path.join(HERE, "圖鑑網站", f), encoding="utf-8").read(), re.M | re.S)[0] for f in ("index.html", "v3.html"))
    assert a == b and "WHERE \"+CPOLD+\"<=\"+cpMs(t)" in a        # 資料庫裡的比較新就不蓋
    for f in ("index.html", "v3.html"):                        # 收到別台的新進度也要再存一次
        page = open(os.path.join(HERE, "圖鑑網站", f), encoding="utf-8").read()
        assert "copyOut({got,st,md})" in page[(i := page.index("ref.onSnapshot?.(")):page.index("unsub=u", i)], f
    return "新的才蓋、讀不到就沿用、不外洩;兩頁一樣、舊進度不蓋新的"


def t_ticks():
    """圖鑑網站的「已收集」和獎章(2026-12-29 改成每天直接跟網站比):只補缺的、只加不減;使用者那份只讀。"""
    import contextlib, io, tempfile
    import codex_web_sync as W
    keep = {k: getattr(W, k) for k in ("collected", "J", "OUT", "stale", "save_mine")}
    argv, mine = sys.argv, []
    with tempfile.TemporaryDirectory() as d:
        try:
            files = {}
            for i, data in (("pig-farm-ai", dict(got={"撲滿": True, "特別的 雜種豬(米色)": True}, st={}, md={"撲滿": [1, 0, 5]})), ("pig-farm-money", dict(got={"撲滿": True, "金撲滿": True})),
                            ("pig-farm", dict(got={"撲滿": True}))):
                files[i] = os.path.join(d, i + ".txt")
                open(files[i], "w", encoding="utf-8").write("說明文字\n" + json.dumps(dict(id=i, version=7, data=data), ensure_ascii=False) + "\n")
            by_no = {n: x for x, n in re.findall(r'"n":"(撲滿|金撲滿)"[^{}]*?"no":(\d+)\}', open(os.path.join(HERE, "圖鑑網站", "index.html"), encoding="utf-8").read())}
            a, b = (int(next(k for k, v in by_no.items() if v == x)) for x in ("撲滿", "金撲滿"))
            W.OUT, W.stale, W.save_mine = d, lambda acct: None, mine.append
            W.collected = lambda acct: [(a, "撲滿"), (b, "金撲滿"), (99999, "沒有的豬")] if acct == "ai" else [(a, "撲滿"), (b, None)]
            W.J = lambda n, dflt: {"pigs": {str(a): dict(s=1, l=1), str(b): dict(s=0, l=0)}} if n == "codex_medal_blue.json" else dflt
            sys.argv = ["x", files["pig-farm"], files["pig-farm-money"], files["pig-farm-ai"]]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                assert W.main() == 0
            got = json.loads(re.search(r"^SITE_TICKS=(.*)$", out.getvalue(), re.M)[1])
            assert len(got) == 1 and (got[0]["op"], got[0]["ifVersion"], got[0]["path"].rsplit("/", 1)[1]) == ("merge", 7, "pig-farm-ai"), got
            put = json.load(open(got[0]["file_path"], encoding="utf-8"))
            assert put["got"] == {"金撲滿": True} and put["st"]["金撲滿"][0] == 1 and put["md"]["撲滿"][:2] == [1, 1] and list(put["md"]) == ["撲滿"], put
            assert mine == [dict(got={"撲滿": True})] and "#99999 沒有的豬" in out.getvalue()
            sys.argv = ["x", os.path.join(d, "壞檔")]
            open(sys.argv[1], "w", encoding="utf-8").write("not found")
            try:
                W.main()
                raise AssertionError("壞檔要停下來")
            except SystemExit as e:
                assert "找不到 got" in str(e)
        finally:
            sys.argv = argv
            for k, v in keep.items():
                setattr(W, k, v)
    return "只補缺的、使用者那份只讀、壞檔就停"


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


def t_layout():
    """遊戲更新後重新找物件的類別位址(假的記憶體):殘留的豬不算、貼圖物件不算、飼料等地上有才認、找不到就不動豬。"""
    import game_layout as G, mumu_poop as P, routine as RT, pen_label
    from struct import pack_into
    HEAP, LAYER, LIST = 0x7a0000000000, 0x7a0000001000, 0x7a0000018000
    LO, HI, PIG, FRAME, NODE, FOOD, BASE = (0x400022b00000, 0x400022c00000, 0x400022b2fb00, 0x400022b5a010, 0x400022b41000, 0x400022b0f000, 0x400022b00010)
    mem = bytearray(0x20000)

    def obj(i, vt, tag=-1, tex=b"", parent=LAYER):
        o = 0x2000 + 0x800 * i
        pack_into("<Q", mem, o, vt), pack_into("<i", mem, o + 0x1a0, tag), pack_into("<Q", mem, o + 0x190, parent | 0xb4 << 56 if parent else 0)
        mem[o + 0x510:o + 0x510 + len(tex) + 2] = bytes([len(tex) * 2]) + tex + b"\0"
        return HEAP + o

    def children(*a):
        pack_into("<QQ", mem, 0x1000 + 0x178, LIST, LIST + 8 * len(a)), pack_into(f"<{len(a)}Q", mem, 0x18000, *a)
    pigs = [obj(i, PIG, 100 + i, b"pig70%d_4.png" % i) for i in range(5)]
    fixed = [obj(5 + i, NODE, t) for i, t in enumerate((10001, 10025, 198))]
    [obj(8 + i, FRAME, 0, b"pig709_4.png", 0) for i in range(6)], [obj(14 + i, BASE, 100, b"pig706_4.png") for i in range(5)]      # 貼圖物件(沒有父物件)、放掉的殘留豬
    food = obj(20, FOOD, 5, b"food01.png")
    children(*pigs, *fixed)
    app = ["~~new==/jp.j_o_e.NewPigCnt-x=="]
    apk = lambda: f"/data/app/{app[0]}/split_config.arm64_v8a.apk"
    maps = lambda p: [(0x400020580000, 0x400020582000, "r--p", apk()), (0x400020900000, 0x400022afd000, "r--p", apk()), (LO, HI - 0x18000, "r--p", apk()), (HI - 0x15000, HI, "rw-p", apk()),
                      (0x72f0ea9e3000, 0x72f0fa9e3000, "r--p", f"/data/app/{app[0]}/base.apk"), (HEAP, HEAP + len(mem), "rw-p", "[anon:scudo:primary]")]
    rd = lambda p, a, n: bytes(mem[a - HEAP:a - HEAP + n])
    many = lambda p, regs: [rd(p, s, e - s) for s, e in regs]
    keep = (G.maps, G.read, G.read_many, G.FILE, P.heap_regions, P.ensure_root, dict(G.A), RT.C, RT.time, pen_label.label)
    with tempfile.TemporaryDirectory() as d:
        try:
            G.maps, G.read, G.read_many, G.FILE, P.heap_regions, P.ensure_root = maps, rd, many, os.path.join(d, "l.json"), lambda p: [(HEAP, HEAP + len(mem))], lambda: 1
            G.A.update(G.V182, app="~~old==/jp.j_o_e.NewPigCnt-y==")
            want = dict(lo=LO, hi=HI, pig=PIG, node=NODE, food=0, app=app[0])
            assert G.learn(1) == want, G.learn(1)
            G.A.update(lo=LO, hi=HI, pig=PIG)                                   # 剛好只有豬的位址沒變、還沒重找 → 掃除機檢查當作讀不到,不會以為壞了去買
            census, P.census = P.census, lambda p, regs=None, area=None: {PIG: [(pigs[0], 1.0, 1.0)]}
            pack_into("<f", mem, 0x1000 + 0x50, 0.0)
            reader, P.read, P.read_many = (P.read, P.read_many), rd, many
            try:
                assert G.stale(1) and P.pen_node(198) is None
                G.A.update(want)
                assert P.pen_node(198) is True and P.pen_node(77) is False
            finally:
                P.census, (P.read, P.read_many) = census, reader
            G.A.update(G.V182, app="~~old==/jp.j_o_e.NewPigCnt-y==")
            ok, how = G.ensure(1)
            assert ok and "重新找到" in how and G.A == dict(want, poop=0) and not G.stale(1) and G.ensure(1) is None
            assert G.learn_food(1, LAYER) == 0
            children(*pigs, food, *fixed)
            assert G.learn_food(1, LAYER) == FOOD == G.A["food"]
            G.A.update(G.V182, app="")
            G.load()                                                            # 別支程式讀檔
            assert G.A == dict(want, food=FOOD, poop=0)
            G.A["poop"], app[0] = 7, "~~again==/jp.j_o_e.NewPigCnt-z=="         # 重裝同一版:位址沒變 → 飼料、便便照舊
            children(*pigs, *fixed)
            assert G.ensure(1) == (True, "遊戲更新過,記憶體位址沒變") and (G.A["food"], G.A["poop"]) == (FOOD, 7)

            said = []
            RT.time, RT.C = types.SimpleNamespace(sleep=lambda s: None), types.SimpleNamespace(screen=lambda: 1)
            say, ai, RT.say, RT.ai = RT.say, RT.ai, (lambda t: None), said.append
            pen = lambda *q: types.SimpleNamespace(p=1, pigs=lambda: (list(q), True))
            try:
                assert RT.layout_ok(pen()) and not said                             # 沒更新:不看豬
                app[0] = "~~v3==/jp.j_o_e.NewPigCnt-w=="
                assert RT.layout_ok(pen(dict(no=1), dict(no=2))) and not said                          # 更新、讀得到 → 照常巡
                app[0], pen_label.label = "~~v4==/jp.j_o_e.NewPigCnt-w==", lambda img: (7, 7)
                assert not RT.layout_ok(pen(dict(no=1), {})) and len(said) == 1 and "7 頭" in said[0]   # 有一頭對不上資料 → 不動豬
                children(*fixed)                                                                       # 小屋沒豬:找不到,也不能把舊的丟掉
                app[0], before = "~~v5==/jp.j_o_e.NewPigCnt-w==", dict(G.A)
                assert not RT.layout_ok(pen()) and len(said) == 2 and G.A == before and G.stale(1)
                pen_label.label = lambda img: (1, 7)
                assert RT.layout_ok(pen()) and len(said) == 2                                          # 真的沒豬 → 下一輪再找
            finally:
                RT.say, RT.ai = say, ai
        finally:
            G.maps, G.read, G.read_many, G.FILE, P.heap_regions, P.ensure_root = keep[:6]
            G.A.clear(), G.A.update(keep[6])
            RT.C, RT.time, pen_label.label = keep[7:]
    return "遊戲更新後自己重新找到位址;找不到就不動豬"


def t_table():
    """攻略站還沒收錄的新活動豬:養法從遊戲自己的資料表讀(2026-12-29 #1222 兩次只餵雜糧都養失敗);要吃兩種的,兩種都吃過才算夠。"""
    import struct
    import tempfile
    import event_new as E
    import event_pigs as V
    import mumu_pig_state as M
    import pig_table as T
    import routine as RT

    def cell(vals):                                 # 照 SQLite 的格式包成一列
        kinds, body = bytearray(), b""
        for v in vals:
            if isinstance(v, str):
                x = v.encode()
                t = 13 + 2 * len(x)
                kinds += bytes([t] if t < 128 else [t >> 7 | 128, t & 127])
                body += x
            elif isinstance(v, float):
                kinds.append(7)
                body += struct.pack(">d", v)
            elif v in (None, 0, 1):
                kinds.append({None: 0, 0: 8, 1: 9}[v])
            else:
                kinds.append(1 if v < 128 else 2)
                body += v.to_bytes(kinds[-1], "big")
        return bytes([len(kinds) + 1]) + bytes(kinds) + body
    raw = lambda no, name, foods, times, hint: [None, no, "", name, "", foods, 0, times, 0, 0, hint, "說明文字" * 12, 3, 3000, 2000, "708-711", 10, "98",
                                                100, 3, 45.3, 0, "2026-11-30 16:00:00", "2030-12-31 23:59:59"]
    burger, secret = raw(1222, "漢堡豬", "1 2", 2, "有點挑食。"), raw(1300, "神秘豬", "", 1, "養成方法不明。")
    data = cell(burger)
    assert list(T.rows_in(b"\x1a\x00\x02abc" * 50 + data + os.urandom(300))) == [burger]
    assert not list(T.rows_in(data[:-30] + bytes(300))) and not list(T.rows_in(data[:40])), "被蓋掉一半的列不能用"
    b = T.row(burger)
    assert (b["foods_zh"], b["eat_times"], b["color"], b["place"], b["source"]) == (["雜糧", "素食MIX"], 2, "米色", [98], "table") and T.row(secret) is None
    assert T.row(raw(1301, "兩種豬", "3 8", 1, "有點挑食。"))["eat_times"] == 2, "兩種都要吃,最少就是兩次"
    assert b["more"] == dict(gap=0, medal=[], low=2000, hint="有點挑食", since="2026-12")
    assert T.row(burger[:21] + [3.9] + burger[22:])["more"]["medal"] == [123.9, 165.3], "網站寫的是 [小章上限, 大章下限]"

    keep = (T.find, E.WEB, E.STATE)
    with tempfile.TemporaryDirectory() as d:
        E.WEB, E.STATE = os.path.join(d, "web.json"), os.path.join(d, "state.json")
        V._cache.pop("rows", None)
        old = {"first": "2026-12-23 11:49", "acct": {"blue": {}}}
        try:
            E._save(E.STATE, {"1222": dict(old), "1300": dict(old), "1400": dict(old)})
            T.find = lambda nos, sec: {n: r for n, r in ((1222, burger), (1300, secret)) if n in nos}
            assert [E.guess(n) for n in (1222, 1300, 14, 1216)] == [True, True, False, False], "一般豬、已有資料的活動豬不用讀"
            RT.out_lines.clear()
            assert RT.learn_new([dict(bType=n) for n in (1222, 1300, 1400, 14)]) and not RT.learn_new([dict(bType=1222), dict(bType=1400, shippable=True)])
            assert RT.out_lines == ["新豬資料:#1222 = 漢堡豬,雜糧+素食MIX 共 2 次,不用放牧,10 小時(遊戲自己的資料表)"], RT.out_lines
            assert [E.guess(n) for n in (1222, 1300, 1400)] == [False, False, True]
            assert M.breeds()[1222]["foods"] == ["雜糧", "素食MIX"] and "x.pNo>1222" not in E.js()
            assert E.todo()[0] == [1300, 1400], "攻略站只要再查讀不到的"
            assert E.seen(1400, "blue"), "試了很久還讀不到 → 叫 AI 上攻略站查"
            E._save(E.STATE, {"1400": dict(first=E.now()), "1300": dict(first=E.now(), hidden=E.now())})
            assert [E.seen(n, "blue") for n in (1400, 1300)] == [False, True], "剛看到、還讀不到的先不叫 AI;遊戲沒寫明的馬上叫"
        finally:
            RT.out_lines.clear()
            T.find, E.WEB, E.STATE = keep
            V._cache.pop("rows", None)
    two, one, free = dict(eatable="12", eat_times=2), dict(eatable="4", eat_times=3), dict(eatable="", eat_times=4)
    got = [M.fed_ok(two, x) for x in ("", "1", "111", "12", "1112")] + [M.fed_ok(one, x) for x in ("1", "14", "4444")] + [M.fed_ok(free, "11111")]
    assert got == [0, 1, 1, 2, 4, 0, 1, 4, 5], got
    pig = dict(no=9, bType=1222, sex="♂", shippable=False, can_eat=True, weight="10", foods=["雜糧"] * 3,
               breed=dict(name="漢堡豬", likes=["雜糧", "素食MIX"], need=2, fed_ok=1, rare=3, exer=False, eat_max=None, lifespan_h=10, interval_min=47))
    assert RT.pick_food(pig) == "素食MIX", "搶吃了兩次雜糧,第二種還是要餵"
    return "資料列讀得出來、壞的不收;兩種都吃過才停"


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
    assert go(1) == (17, [39], 2, [77]) and go(2) is None                                    # 野豬借不到(2026-12-29 實測),只剩兩步的
    assert go(6)[1:] == ([802], 2, [131]) == go(15)[1:] and go(802)[1:] == ([131], 1, [131])        # 中間種是圖鑑外的也要走
    assert go(12)[1:] == ([80], 1, [80]) and go(12, {80})[1:] == ([800], 2, [13]) and go(12, {80, 800}) is None
    assert CB.plan(1, got) is None and CB.plan(1, got - {63})["mate"] == 74                  # 雜種豬 ♀ 只借配一次就有的
    assert B.covered([(800, "♀"), (800, "♂")], [], got) == {800, 13} and B.covered([(12, "♀"), (64, "♀"), (20, "♂")], [[164]], got) == {80, 141, 164}
    w = B.parent_worth(got)
    assert w[51] == w[161] == (0.6, 0.0) and 0 < w[6][0] < w[8][0] and 12 not in B.parent_worth(got, [(12, "♀"), (12, "♀")], [[13]])
    assert w[64][0] > 0 == w[64][1] and B.parent_worth(got, [(64, "♀")])[20] == (0.0, 0.6)                # 中國雜種豬:先找 ♀,有了才要另一種的 ♂
    wild = B.parent_worth(got, [(29, "♀")])                                                  # 野家混合豬:先找野豬(公母都行),有了才要另一個性別的肉色雜種豬
    assert min(w[29]) > 0 and 1 not in w and wild[1] == (0.0, 0.6) and 29 not in wild and 44 in B.covered([(29, "♀"), (1, "♂")], [], got)
    boar = lambda b, sex, **k: dict(no=1, bType=b, sex=sex, paired=False, rented=False, **k)
    assert "野家混合豬" in B.male_pair(29, got, [])[0] and B.male_pair(29, got, [boar(29, "♀")])[0] is None is B.male_pair(29, got | {44}, [])[0]

    at = lambda h: time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - h * 3600))
    row = lambda b, sex, h=1, **k: dict(bType=str(b), sex=sex, place="2", isAlive="1", placeIn=at(h), **k)
    rows = {1: row(12, "1"), 2: row(12, "1", 49), 3: row(143, "0", 60), 4: row(30, "1"), 5: row(51, "1", 3), 6: row(207, "0", rentaldate="x")}
    names, ab = B.recipes()[1], {}
    new = lambda pend=(): sorted(p["no"] for p in (lambda b: (CB.takeover(rows, dict(pigs=[]), b, set(rows), got, names, ab, True, pend), b)[1])(dict(pigs=[], log=[], mode="on"))["pigs"])
    assert new() == [2, 4, 6] and new({80, 800, 207}) == [1, 2, 4, 5, 6], (new(), new({80, 800, 207}))         # 借得到的等 48 小時;目標都在養了就不用等
    rows, old = {8: row(29, "1", 99), 9: row(1, "0", 3)}, rows
    assert new() == [] and CB.own_boar(29, rows, got)[1] == 44                                # 自己的野豬在等,肉色雜種豬不拿去雜種互配
    rows.pop(8)
    assert new() == [9]
    rows = old
    assert CB.carrying([], rows, got) == set() and 207 in CB.carrying([], {7: row(207, "0")}, got)      # 借來的公豬不算在養
    assert CB.own_boar(143, rows, got)[1] == 163 and CB.own_boar(143, rows, got | {163})[1] is None

    q = lambda b, sex: dict(no=1, bType=b, sex=sex, breed={})
    st = lambda *pigs: dict(pigs=list(pigs), mode="on", done=[])
    pig = lambda b, sex, **k: dict(no=9, bType=b, sex=sex, name="x", **k)
    mom, mix = pig(18, "♀", paired="a"), pig(2, "♀", paired="a")
    assert pill.mix_gender(st(mix), mix, got=got) == "f"                                      # 兩頭雜種互配 → 要精英 ♀
    done = got | {163}
    assert pill.mix_gender(st(mom, pig(2, "♀")), mom, got=done) == "m" and pill.mix_gender(st(mom, pig(2, "♂")), mom, got=done) == "f"
    assert pill.mix_gender(st(mom), mom, [[5, "♀", "雜種豬", 3, "可出貨"]], done) == "m"           # 小屋裡在養的也算
    assert breed.active(st(), got) and not breed.active(st(), got | {163, 164}) and not breed.active(st(), set())
    keep = B.collected, W.herd, W.plaza_herd, W.sows, CB.load
    try:
        B.collected, W.herd, W.plaza_herd, W.sows, CB.load = lambda: got, lambda: [(1, "♀"), (29, "♂")], list, list, lambda: dict(mode="on")
        assert CB.direct(1, "♀") is None                                                     # 野豬還沒進廣場
        W.plaza_herd = lambda: [(29, "♂")]
        assert "野豬" in CB.direct(1, "♀") and CB.direct(1, "♂") is None is CB.direct(2, "♀")
        pen = [[1, "♂", "精英豬", 143, "01-01 01:00"], [2, "♂", "佛豬", 43, "01-01 02:00"], [3, "♀", "雜種豬(肉色)", 1, "01-01 01:00"], [4, "♀", "雜種豬(白色)", 5, "01-01 03:00"]]
        assert "no2 " in breed.pen_mate(pig(116, "♀"), pen) and "no4 " in breed.pen_mate(pig(2, "♂"), pen)      # 要去配新圖鑑的不寫成對象
        W.sows = lambda: [[44]]
        assert CB.direct(1, "♀") is None                                                     # 已經懷著了
    finally:
        B.collected, W.herd, W.plaza_herd, W.sows, CB.load = keep
    out = "  no341 ♀ 婚禮豬★4 p164 疫苗✗ (1,2) 不挑食 餵14/6 38分後可餵 預計12-29 06:09\n  no345 ♂ 大 黑豬★5 p50 疫苗✓ (1,2) 只吃玉米 餵9/6 【可出貨】\n"
    assert H.pen_now(out) == [[341, "♀", "婚禮豬", 164, "12-29 06:09"], [345, "♂", "大 黑豬", 50, "可出貨"]], H.pen_now(out)
    return "路線、接手、公母、手上有的不重複"


def t_boar():
    """精英豬收集過之後:♀ 不限飼料錢;♂ 只留一頭等 ♀(差價 + 省下的租金),第二頭只值差價;還沒收集的照舊不限。"""
    import codex_watch, hunt_plan, routine as RT
    pig = lambda no, kg, sex="♂", h=25, b=143, grown=False: dict(no=no, bType=b, sex=sex, weight=str(kg - 120), shippable=grown, foods=["雜糧"],
                                                           breed=dict(name=f"豬{no}", likes=["不挑食"], fed_ok=1, need=10, interval_min=48, lifespan_h=26,
                                                                      grown_eta=(RT.dt.datetime.now() + RT.dt.timedelta(hours=h)).strftime("%m-%d %H:%M")))
    got, herd, a, b = {143, 142}, [], pig(350, 156.7, h=8), pig(360, 121.7)
    patch = [(RT, "IS_BLUE", True), (hunt_plan, "collected", lambda acc: (got, None)), (codex_watch, "plaza_herd", lambda: herd), (RT.grow_weight, "fail_for", lambda p: None)]
    keep = [(o, k, getattr(o, k)) for o, k, _ in patch]
    try:
        for o, k, v in patch:
            setattr(o, k, v)

        def food(q, *pen):
            RT._WANT.clear()
            RT.pick_boar(pen or (q,))
            return RT.pick_food(q)
        did = food(a, a, b), food(b, a, b), set(RT.BOAR)
        assert did == ("玉米", "雜糧", {350}), did                                                      # 2026-12-29 的實況:no360 不再花約 16000pt
        assert RT.weight_cap(a) == 2000 + RT.RENT and RT.weight_cap(b) == 2000
        assert food(b) == "雜糧" and RT.BOAR == {360}                                                  # 只有一頭,但差 38kg:借公豬比較便宜
        assert food(pig(5, 121.7, "♀")) == "高級MIX"                                                   # ♀ 借不到,花多少都養
        herd = [(143, "♂")]
        assert food(a, a) == "玉米" and not RT.BOAR and RT.weight_cap(a) == 2000                       # 廣場已經有一頭:快到的還是養完(剩下的比差價少)
        assert food(pig(6, 145), pig(6, 145)) == "雜糧"
        herd = [(143, "♀")]
        assert food(a, pig(7, 158), a) == "玉米" and RT.BOAR == {7}
        got = {142}
        assert food(b, a, b) == "高級MIX" and RT.weight_cap(b) is None                                 # 精英豬還沒收集:不限
        got = {142, 143, 163}
        assert RT._WANT.clear() or RT.weight_cap(a) == 2000 and RT.weight_cap(pig(5, 150, "♀")) == 2000   # 純種豬也有了:只看差價
        RT.IS_BLUE = False
        assert food(b, a, b) == "雜糧" and not RT.BOAR and RT.weight_cap(b) == 2000                     # 賺錢號照舊
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
        RT._WANT.clear(), RT.BOAR.clear()
    return "第二頭精英 ♂ 不再花大錢養重"


def t_heavy():
    """週任務要 160kg 的豬(跑真正的 routine._main):長成了還不夠重就留著吃雜糧,快截止才餵玉米;夠了從小屋直接出貨、不進廣場;其他豬照常賣。"""
    import datetime as dt
    import numpy as np
    import event_board, event_plan, pen_label, routine as RT, weekly_goal as W
    C, R, clk, now, lim = RT.C, RT.R, [1.8e9], dt.datetime.now(), [None]
    pigs, fed, sold = {}, [], []
    pigs.update({1: dict(kg=157.0, sex="♀", ate=clk[0] - 3600), 2: dict(kg=139.0, sex="♂", ate=clk[0] - 3600), 3: dict(kg=130.0, sex="♂", ate=clk[0] - 3600, young=1)})

    class Pen:
        def pigs(self):
            ago = {n: (clk[0] - p["ate"]) / 60 for n, p in pigs.items()}
            return [dict(no=n, tex=n, addr=n, x=100 * n, y=900, bType=46, sex=p["sex"], sick=False, status=0, linked=True, shippable=not p.get("young"),
                         weight=str(p["kg"] - 120), can_eat=ago[n] >= 47, eat_in_min=max(0, round(47 - ago[n])), minSinceEat=round(ago[n], 1), asleep=False,
                         foods=["雜糧"] * 12, vaccinated=False, vac_uncertain=False,
                         breed=dict(name=f"豬{n}", likes=["不挑食"], rare=3, fed_ok=12, need=1, interval_min=47, price=3000, lifespan_h=16, exer=False,
                                    grown_eta=(now + dt.timedelta(hours=8 if p.get("young") else -1)).strftime("%m-%d %H:%M"))) for n, p in pigs.items()], True

        def row(self, no):
            return {"weight": "39"}

    def feed(pen, q, food, group):
        fed.append((q["no"], food))
        pigs[q["no"]].update(ate=clk[0], kg=pigs[q["no"]]["kg"] + 1.6)
        return "ok"

    def ship(pen, q):
        sold.append((q["no"], round(pigs.pop(q["no"])["kg"], 1)))
        return True

    def once(goal=1, hours=120):
        W.rows = lambda acc, t=None: [dict(kind="kg", kg=160, left=goal - sum(k >= 160 for _, k in sold), deadline=now + dt.timedelta(hours=hours))]
        fed.clear()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert RT._main() == 0
        clk[0] += 48 * 60
        return list(fed), buf.getvalue()
    fake = types.SimpleNamespace(time=lambda: clk[0], sleep=lambda s: clk.__setitem__(0, clk[0] + s), strftime=time.strftime, localtime=time.localtime)
    no = lambda *a, **k: (_ for _ in ()).throw(AssertionError("不該進廣場"))
    patch = [(RT, "Pen", Pen), (RT, "layout_ok", lambda pen: True), (RT, "to_pen", lambda *a: True), (RT, "feed", feed), (RT, "ship", ship), (RT, "money_keep", no), (RT, "time", fake), (RT, "DRY", False),
             (RT, "load_state", dict), (RT, "IS_BLUE", False), (RT, "ACCOUNT", "money"), (RT, "shot", lambda: np.zeros((1600, 900, 3), np.uint8)), (R, "owned", lambda: False),
             (R, "ranch_pigs", list), (C, "subprocess", types.SimpleNamespace(run=lambda *a, **k: None)), (RT, "user_here", lambda img: False),
             (RT.feed10, "result", lambda *a: None), (RT.feed10, "sold", lambda *a: None), (W, "rows", None), (sys, "argv", ["routine.py"]),
             (event_board, "limited", lambda t=None: lim[0]), (event_plan, "current", lambda *a: None), (event_plan, "waiting", lambda *a: None), (pen_label, "board", lambda img: "活動已報名|×45")]
    keep = [(o, k, getattr(o, k)) for o, k, _ in patch]
    try:
        for o, k, v in patch:
            setattr(o, k, v)
        f1, t1 = once()                                       # 157 → 158.6:留著;139 的照常賣
        assert sold == [(2, 139.0)] and sorted(f1) == [(1, "雜糧"), (3, "雜糧")] and "週任務要 160kg" in t1, (sold, f1, t1)
        assert "體重目標 豬1 no1(週任務):158.6/160.1kg,餵雜糧,還要約 0pt,長成後約再留 2 小時" in t1, t1
        f2, t2 = once(hours=4)                                # 快截止 → 玉米;158.6 → 160.2:同一輪收尾就出貨
        assert sold[1:] == [(1, 160.2)] and (1, "玉米") in f2 and "直接出貨" in t2, (sold, f2, t2)
        f3, t3 = once()                                       # 任務做完 → 剩下的照平常養
        assert f3 == [(3, "雜糧")] and "週任務" not in t3 and not RT.HEAVY, (f3, t3)
        # 期間限定狩獵場開著 → 長成就出貨:週任務差一點的、差 1 次就滿 10 次的都不留(使用者 2027-01-01);賣掉走平常那條路
        real_hold, real_keep, RT.ship_or_keep = RT.feed10.hold, RT.ship_or_keep, ship
        try:
            for at, want in ((None, []), ((now - dt.timedelta(hours=2), now + dt.timedelta(hours=40), 2026), [1])):
                lim[0], RT.feed10.hold = at, lambda q, f, p, **k: real_hold(dict(q, foods=["雜糧"] * 9), f, p, st=dict(grown_eats=True), **k)
                for goal in (0, 1):
                    pigs.clear(), sold.clear()
                    pigs[1] = dict(kg=158.0, sex="♂", ate=clk[0] - 600)
                    _, t4 = once(goal)
                    assert [n for n, _ in sold] == want and ("留著再餵" in t4) == (not want), (at, goal, sold, t4)
            # 活動快開始、還沒報名 → 長成的先不出貨;活動開著 → 最後讀一次看板;活動狀態讀不到 → 照平常賣
            lim[0], RT.feed10.hold = None, lambda *a, **k: None
            for state, want, board in (((None, dt.datetime(2027, 1, 8, 12)), [], False), ((dict(kind="出貨"), None), [1], True), (None, [1], False)):
                pigs.clear(), sold.clear()
                pigs[1] = dict(kg=140.0, sex="♂", ate=clk[0] - 600)
                event_plan.current, event_plan.waiting = (lambda a: state[0]), (lambda a: state[1])
                _, t5 = once(0)
                assert [n for n, _ in sold] == want and ("活動 01-08 12:00 開始,報名了再出貨" in t5) == (not want) and ("\n看板 活動已報名|×45\n" in t5) == board and ("活動狀態讀不到" in t5) == (state is None), (state, sold, t5)
        finally:
            RT.feed10.hold, RT.ship_or_keep = real_hold, real_keep
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
        RT.HEAVY.clear()
    return "157kg 長成 → 雜糧、快截止玉米 → 160.2kg 出貨;限定狩獵場開著就直接出貨;活動報名前先不出貨"


def t_ship():
    """拖豬上卡車(假的小屋,手指按到誰就拖誰):兩頭疊在一起也不會賣錯、不會放錯進廣場;最後一刻才跳出的通知不算失敗。"""
    import numpy as np
    import plaza
    import routine as RT
    import weekly_goal as W
    C, B = RT.C, RT.BODY
    ME, HER = 307, 305                                      # 要賣的、站在一起(蓋在上面)的那頭;2026-12-30 02:22 真的賣錯的就是這兩頭
    tmp = tempfile.TemporaryDirectory()
    img = np.random.default_rng(1).integers(0, 255, (1600, 900, 3), np.uint8)

    def world(call, walk, left=False):
        """walk(手指, 自己的位置) → 沒被抓著的 ME 自己走到哪。回傳 (結果, 賣掉或放進廣場的, 按了幾次 X, 抓了幾次)。"""
        off = 450
        pos = {ME: ((-19 if left else 431), 875), HER: ((-10 if left else 440), 880)}
        s = dict(down=False, held=None, view=0, dialog=None, x=0, downs=0)
        gone = []

        def adb(*a):
            if "motionevent" not in a:
                return None
            act, x, y = a[3], int(a[4]) - s["view"], int(a[5])
            if act == "DOWN":
                s["downs"] += 1
                s["held"] = next((n for n in (HER, ME) if n in pos and B[0] <= x - pos[n][0] <= B[1] and B[2] <= y - pos[n][1] <= B[3]), None)
            if s["held"]:
                pos[s["held"]] = (x, y)
            s["down"] = act != "UP"
            if s["held"] != ME and act == "MOVE":
                pos[ME] = walk((x, y), pos[ME])
            if act == "UP":
                if s["held"] and (int(a[4]), y) == RT.TRUCK:
                    s["dialog"], pos[s["held"]] = s["held"], (667, 421)
                s["held"] = None

        def tap(x, y):
            if s["dialog"] and (x, y) == RT.DIALOG_X:
                pos[s["dialog"]], s["dialog"], s["x"] = (667, 652), None, s["x"] + 1
            elif s["dialog"] and (x, y) in ((319, 992), plaza.PLAZA_BTN):
                gone.append(s["dialog"])
                del pos[s["dialog"]]
                s["dialog"] = None

        class Pen:
            p, regs, before = 0, [], None
            pos = staticmethod(lambda a: pos[a])
            asleep = staticmethod(lambda a: False)
            row = staticmethod(lambda no: {"isAlive": "1"} if no in pos else None)
            sprite_addrs = staticmethod(lambda: [(n, f"pig{n}_") for n in pos])
            pigs = staticmethod(lambda: ([dict(no=n, tex=n, addr=n, x=p[0], y=p[1], place="0", bType=n) for n, p in pos.items()], True))
        clk = [0.0]
        fake = types.SimpleNamespace(time=lambda: clk[0], sleep=lambda t: clk.__setitem__(0, clk[0] + t), strftime=time.strftime)
        view = lambda left, layer=None: s.__setitem__("view", off if left else 0) or s["view"]
        patch = [(RT, "HERE", tmp.name), (RT, "time", fake), (RT, "read", lambda p, a, n: b"\0" * n), (RT, "DRY", False), (RT, "wait_truck", lambda *a: True), (RT, "to_pen", lambda *a: True),
                 (RT, "shot", lambda: img), (RT, "ship_dialog", lambda i: (319, 992) if s["dialog"] else None), (RT, "settle", lambda *a: 0), (RT, "pt_now", lambda: 1000), (RT, "Pen", Pen),
                 (RT, "retry_count", lambda *a, **k: 1), (RT, "note_codex_pending", lambda n: None), (W, "shipped", lambda *a: None), (plaza, "time", fake), (plaza, "ocr_lines", lambda p: []),
                 (plaza, "peek_count", lambda: (2, 6)), (C, "adb", adb), (C, "tap", tap), (C, "set_view", view), (C, "shift_now", lambda p, layer: 99 if s["down"] and not s["held"] else 0),      # 按到空地 → 小屋跟著捲
                
                 (C, "screen", lambda: img), (C, "imwrite", lambda *a: None), (C, "pen_tab", lambda i: True), (C, "on_pen", lambda i, t: True), (C, "tab_on", lambda i, n: False)]
        keep = [(o, k, getattr(o, k)) for o, k, _ in patch]
        try:
            for o, k, v in patch:
                setattr(o, k, v)
            r = call(Pen(), dict(no=ME, tex=ME, bType=ME, sex="♂", x=0, y=0, breed=dict(name="譚沃思豬")))
        finally:
            for o, k, v in keep:
                setattr(o, k, v)
        return r, gone, s["x"], s["downs"]

    away = lambda f, me: (me[0] - 5, me[1])                 # 自己往反方向走(真的發生的那次):手指按的是別頭 → 放開重抓
    near = lambda f, me: (f[0] - 5, f[1] - 5) if fooled.pop(0) else me      # 剛好走到手指旁邊,看起來像抓到了 → 靠車上那頭核對
    try:
        for call, ok in ((RT.ship, True), (plaza.move, 0)):
            for left in (False, True):
                r, gone, x, downs = world(call, away, left)
                assert (r, gone, x) == (ok, [ME], 0) and downs >= 2 + left, (call.__name__, left, r, gone, x, downs)
            fooled = [True] + [False] * 99
            r, gone, x, _ = world(call, near)
            assert (r, gone, x) == (ok, [ME], 1), ("上車的是別頭 → 按 X 放回去,再抓對的", call.__name__, r, gone, x)
    finally:
        tmp.cleanup()

    grabs = {RT.pick_grab(types.SimpleNamespace(pos=lambda a: (540, 880)), 1, 431, 875, 0, [2], k) for k in range(6)}
    assert grabs == {(0, 30), (-35, 25), (0, 0), (0, 55)}, ("右邊站著別頭 → 重試也不往那邊按", grabs)

    # 回小屋:三次都在讀取畫面,最後一眼才跳出「進貨成功了」→ 關掉再看;一直關不掉才算失敗
    seen, shots = [], []
    patch = [(RT, "shot", lambda: shots[0] if len(shots) == 1 else shots.pop(0)), (C, "popup", lambda i: ("ok", 1, 1) if i == "通知" else None), (C, "dismiss", lambda i: seen.append(i)),
             (C, "pen_tab", lambda i: i != "讀取中"), (C, "on_pen", lambda i, t: i == "小屋"), (C, "tap", lambda *a: None), (C, "set_view", lambda *a: 0), (RT.R, "in_ranch", lambda i: False),
             (RT, "close_left_open", lambda i: False), (RT, "keep_fail_shot", lambda: seen.append("失敗")), (RT, "time", types.SimpleNamespace(sleep=lambda t: None, time=lambda: 0))]
    keep = [(o, k, getattr(o, k)) for o, k, _ in patch]
    try:
        for o, k, v in patch:
            setattr(o, k, v)
        for shots[:], want in ((["讀取中"] * 3 + ["通知", "小屋"], (True, ["通知"])), (["小屋"], (True, [])), (["通知"], (False, None))):
            seen.clear()
            r = RT.to_pen()
            assert r == want[0] and (want[1] is None and seen[-1] == "失敗" or seen == want[1]), (r, seen)
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
    return "疊在一起也不賣錯、不放錯;晚跳出的通知不算失敗"


def t_sows():
    """週任務「配種出 N 隻」:還差幾頭就多配幾次。新圖鑑的先配、雜種 ♀ 不拿來湊;不餵藥、不為牠買母豬用地板;要不要放進廣場。"""
    import numpy as np
    import datetime as dt
    import breed, codex_breed as K, codex_watch, event_board, hourly as H, plaza, routine as RT, weekly_goal as W
    got = set(range(1, 300)) - {7, 13, 44, 77, 80, 131, 141, 163, 164, 207}
    hold, end = [None], dt.datetime(2027, 1, 3, 12)
    calls, more, st = [], [0], {}
    row = lambda b: dict(bType=str(b), sex="1", place="2", isAlive="1", placeIn=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()))
    rows = {3: row(30), 4: row(31), 5: row(12), 6: row(2)}                                            # 30、31 配不出新圖鑑;12 可以;2 是雜種豬
    pz = types.SimpleNamespace(look=lambda: dict(rows), no_rent=lambda n: True)
    rt = types.SimpleNamespace(C=types.SimpleNamespace(goto_tab=lambda t: True, screen=lambda: np.zeros((1600, 900, 3), np.uint8)))

    def rent(RT_, pz_, pig, want, *a):
        calls.append(pig["no"])
        return "ok", "", 500, "便宜的公豬"
    fast = types.SimpleNamespace(**dict(vars(time), sleep=lambda s: None))          # 等畫面的時間不用真的等
    patch = [(K, "MONEY", False), (K, "time", fast), (K, "rent_for", rent), (K, "own_nos_now", lambda: set(rows)), (K, "load", lambda: st), (K, "save", lambda s: None), (K, "others", lambda *a: []),
             (K, "takeover", lambda *a: []), (K, "quota", lambda: -1), (K.B, "collected", lambda: got), (K.pill, "medicate", lambda *a: []), (breed, "Plaza", lambda rt_: pz),
             (breed, "load", lambda: dict(pigs=[], log=[], mode="on")), (breed, "save", lambda s: None), (codex_watch, "save_plaza", lambda r: None),
             (W, "sows", lambda acc, now=None: more[0]), (W, "pregnant", lambda acc: 1), (plaza, "peek_count", lambda: (3, 6)), (RT, "to_pen", lambda *a: True), (RT, "ACCOUNT", "blue"),
             (H, "load", None), (H, "run_py", None), (event_board, "running", lambda now=None: hold[0])]
    keep = [(o, k, getattr(o, k)) for o, k, _ in patch]

    def go(money, n, quota=-1):
        calls.clear()
        st.clear()
        st.update(mode="on", pigs=[], pairs=0, born=0, spent=0, fail={}, log=[])
        K.MONEY, more[0], K.quota = money, n, lambda: quota
        K.tend(rt)
        return list(calls)
    try:
        for o, k, v in patch:
            setattr(o, k, v)
        assert go(False, 0) == [5] and go(False, 1) == [5, 3] and go(False, 9) == [5, 3, 4], (go(False, 0), go(False, 1), go(False, 9))
        assert [p.get("mission") for p in st["pigs"]] == [None, True, True] and st["pigs"][1]["pill_for"] == st["pigs"][1]["paired"] and "pill_for" not in st["pigs"][0]
        assert go(True, 0) == [] and go(True, 2) == [3, 4] and all(p["mission"] for p in st["pigs"])
        assert go(True, 0, quota=3) == [3, 4, 5] and not any(p.get("mission") for p in st["pigs"])             # 平常要配的次數還沒滿:照舊

        # 期間限定狩獵場開著(2027-01-01 使用者同意):不配新的、生好的小豬先不接;公豬照樣不租出去;關了就恢復
        took, pz.deliver, pz.ship = [], lambda n: (took.append(n), "ok")[1], lambda p: 100
        mom = lambda: dict(no=7, name="母豬", bType=30, sex="♀", rare=3, paired="2026-12-31 00:00", user=True, goal="使用者配的")
        hold[0] = end
        assert go(False, 9) == [] == go(True, 9, quota=3), "開著的時候不配"
        rows[7] = dict(row(30), isPair="1")
        for h, want in ((end, []), (None, [7])):
            hold[0] = h
            st.update(pigs=[mom()], fail={})
            more[0], K.MONEY, K.quota = 0, True, lambda: -1
            said = K.tend(rt)
            assert took == want and any("01-03 12:00 後再接" in x for x in said) == bool(h), (took, said)
        rows.pop(7)
        hold[0] = None
        pig = lambda **k: dict(dict(no=8, name="豬", bType=30, sex="♀", rare=2, since="2026-12-31 08:00"), **k)
        act0, breed.active = breed.active, lambda *a: True
        try:
            d = lambda p, h, cnt=(2, 6), r=None: breed.decide(p, r or row(30), cnt, {"pigs": [p]}, dt.datetime(2027, 1, 1, 14), (), h)
            assert d(pig(), None)[0] == "ship" and d(pig(), end)[0] == "wait" and "01-03 12:00" in d(pig(), end)[1], "停配的時間不算進「等 24 小時」"
            assert d(pig(), end, (6, 6))[0] == "ship" and d(pig(paired="2026-12-31 08:00"), end, r=dict(row(30), isPair="1")) == ("wait", "小豬等 01-03 12:00 後再接" + breed.HOLD_WHY)
        finally:
            breed.active = act0
        K.quota = lambda: -1
        keep_ = lambda n, b=30: (more.__setitem__(0, n), RT.mission_keep("豬", dict(no=1, bType=b)))[1]
        assert keep_(1) and not keep_(0) and not keep_(1, 900)                                              # 3/6 頭還放得下;任務做完、活動豬不放
        plaza.peek_count = lambda: (4, 6)
        assert not keep_(1)                                                                               # 要留 2 格給配新圖鑑的
        left = lambda n, cnt: (more.__setitem__(0, n), setattr(plaza, "peek_count", lambda: (cnt, 6)), RT.money_keep("豬", dict(no=1)))[2]
        with contextlib.redirect_stdout(io.StringIO()):
            assert left(3, 2) and not left(1, 2) and not left(0, 0) and not left(9, 3)                      # 等著的夠了、任務做完、滿 3 頭 → 出貨
            more[0] = 3
            plaza.peek_count = lambda: (2, 6)
            assert RT.money_keep("豬", dict(no=1, breed=dict(event=False))) and not RT.money_keep("豬", dict(no=1, breed=dict(event=True))) and not RT.money_keep("豬", dict(no=1, sick=True)), "活動豬、病豬不能配種"
        ran = []
        H.run_py = lambda c, a, timeout=900: (ran.append(a[0]), (0, ""))[1]
        for mission, n in ((True, 0), (None, 1)):
            H.load = lambda f, d, m=mission: dict(pigs=[dict(sex="♀", paired="x", mission=m)]) if f.startswith("codex_breed") else {}
            H.buy_sow_floor(H.cfg(True), True, {}, 20000, [], [])
            assert len(ran) == n, (mission, ran)
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
    return "BLUE、賺錢號都照還差的配"


def t_weekly():
    """每週任務(2026-12-29 使用者:能解的都要解):還差幾頭算得對、該做的有做、做完或過期就停。"""
    import datetime as dt
    import codex_breed as K, event_board, feed10, hourly as H, hunt_daily, routine as RT, stock_plan, weekly_goal as W
    kinds = {"出貨15隻豬": "ship", "出貨15隹": "ship", "出貨10隻母豬": "sow", "出貨5隻公豬": "boar", "出貨2隻160kg以上的豬": "kg", "累積出貨點數達到20000pt": "pt",
             "從小豬狩獵中獲取10隻小豬": "hunt", "從養殖中心進貨15、": "buy", "配種出10隻小豬": "breed", "在拍賣中成功競拍5隻小豬": "bid",
             "出貨3隻★4以上的豬": None, "從養殖中心進貨5隻A級小豬": None, "餵食50次": None}
    assert {k: W.parse(k)[0] for k in kinds} == kinds and W.parse("出貨2隻160kg以上的豬")[1] == 160
    now, end = dt.datetime(2026, 12, 30, 9, 0), "2027-01-03 23:59"
    keep = [(o, k, getattr(o, k)) for o, k in ((event_board, "limited"), (W, "HERE"), (K, "HERE"), (hunt_daily, "HERE"), (H, "run_py"), (H, "record"), (H, "run_hunt"), (H.strategy, "get"),
                                               (H, "test_pick"), (H, "hunt_plan_lines"), (H, "stock_order_lines"), (stock_plan, "rank"), (stock_plan, "best_buy"),
                                               (hunt_daily, "event_option"), (hunt_daily, "backfill"), (hunt_daily, "kept_since"), (hunt_daily, "mission_option"))]
    with tempfile.TemporaryDirectory() as d:
        put = lambda f, x: open(os.path.join(d, f), "w", encoding="utf-8").write(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))
        task = lambda t, p, n, s="進行中": dict(task=t, progress=p, target=n, status=s, reward="SPECIAL狩獵券", qty=1)
        week = lambda acc, *m, at="2026-12-29 21:10", till=end: put(f"weekly_{acc}.json", dict(updated=at, deadline=till, missions=list(m)))
        try:
            W.HERE = K.HERE = hunt_daily.HERE = d
            event_board.limited = lambda t=None: None
            left = lambda acc, kind, t=now: (W.goal(acc, kind, t) or {}).get("left")
            # 還差幾頭:任務頁讀過之後做到的要扣掉
            week("money", task("出貨2隻160kg以上的豬", 0, 2), task("配種出10隻小豬", 3, 10), task("出貨15隻豬", 15, 15, "已領"), task("在拍賣中成功競拍5隻小豬", 2, 5))
            assert (left("money", "kg"), left("money", "breed"), left("money", "ship"), left("money", "bid")) == (2, 7, None, 3)
            W.shipped("money", dict(no=5, weight="40.2", breed=dict(name="豬")), now)
            W.shipped("money", dict(no=6, weight="39.8", breed=dict(name="豬")), now)
            put("codex_breed_state_money.json", dict(log=["2026-12-29 20:00 甲 生了小豬,已排隊", "2026-12-30 08:00 乙 生了小豬,已排隊"],
                                                     pigs=[dict(sex="♀", paired="2026-12-30 08:30"), dict(sex="♂", paired="2026-12-30 08:30"), dict(sex="♀", paired="x", born=True),
                                                           dict(sex="♀", paired="x", missing="2026-12-30 08:40")]))      # 最後這頭使用者自己接了小豬
            put("breed_keep.json", dict(money=dict(breed_until=25)))
            put("account_snapshot.json", {"賺錢號": dict(breed=26)})
            assert (left("money", "kg"), left("money", "breed"), W.sows("money", now)) == (1, 6, 5)
            assert W.sows("money", dt.datetime(2027, 1, 3, 21)) == 0 and W.rows("money", dt.datetime(2027, 1, 4)) == [] and W.rows("blue", now) == []      # 生不出來了、過期、沒資料
            assert len(W.for_user(now)) == 1 and "3 隻" in W.for_user(now)[0] and "AI" in W.how("餵食50次")
            # 進貨、狩獵:照天數平均分,提早一天做完
            buys = lambda n: put("events.jsonl", "".join('{"t": "2026-12-30T0%d:00:00", "account": "blue", "kind": "buy"}\n' % i for i in range(1, n + 1)))
            week("blue", task("從養殖中心進貨15隻小豬", 3, 15))
            got = []
            for n in range(6):
                buys(n)
                got.append(W.due("blue", "buy", now))
            assert got == [True, True, True, False, False, False], got                                   # 差 12、還有 4 天 → 今天 3 頭
            # 養重:先餵雜糧,長成了還差一點 → 留著;截止前 2 天還不夠 → 玉米;留太久、來不及 → 不養
            foods, last = list(RT.FOOD_X), dt.datetime(2027, 1, 3, 23)
            pig = lambda kg, h, no=1, **k: dict(dict(no=no, weight=kg - 120, shippable=h <= 0, breed=dict(name=f"豬{no}", interval_min=47, likes=["不挑食"],
                                                grown_eta=(now + dt.timedelta(hours=h)).strftime("%m-%d %H:%M"))), **k)
            plan = lambda kg, h, t=now: W.kg_plan(pig(kg, h), 160.1, foods, RT.PRICE, last, t)
            a, b, c, e = plan(152, 30), plan(140, 16.4), plan(158, -1), plan(160.4, -1)
            assert (a["food"], a["cost"]) == ("雜糧", 0) and (b["food"], b["pt"]) == ("雜糧", 0) and 9 < b["stay"] < 13 and abs(b["cost"] - b["stay"] * W.SLOT_PT) < 20, (a, b)
            late = [plan(150, 100, dt.datetime(2027, 1, d, 12)) for d in (1, 2, 3)]                      # 同一頭:還有 2 天多、剩 1 天半來得及 → 雜糧;剩 11 小時 → 玉米
            assert [p["food"] for p in late] == ["雜糧", "雜糧", "玉米"] and 1500 < late[2]["pt"] < 2500, late
            assert 0 < c["stay"] < 4 and c["cost"] < 1500 and e["cost"] == 0, (c, e)
            assert plan(150, -35) is None and plan(150, 130) is None                                     # 快變老豬了養不到、截止後才長成
            # 期間限定狩獵場開著時長成 → 不算長成後留著的那幾餐;挑食豬也不為了湊 10 次多買餵不完的飼料
            lim = (dt.datetime(2026, 12, 30, 12), dt.datetime(2027, 1, 1, 12), 2026)
            event_board.limited = lambda t=None: lim if (t or now) < lim[1] else None
            fussy = lambda h, n: feed10.extra(dict(pig(140, h), can_eat=False, foods=["素食MIX"] * n), ["素食MIX"], RT.PRICE, now, dict(grown_eats=True))
            assert plan(158, -1, dt.datetime(2026, 12, 30, 13)) is None and plan(158, -1)["stay"] > 0 and plan(150, 60)["stay"] == 0
            assert [feed10.rush(pig(140, h)["breed"], now) for h in (-1, 2, 4, 50, 52)] == [False, False, True, True, False]
            assert (fussy(2, 7), fussy(4, 5), fussy(4, 4), fussy(52, 4)) == ("素食MIX", "素食MIX", None, None if 6 * RT.PRICE["素食MIX"] > feed10.MAX_COST else "素食MIX")
            event_board.limited = lambda t=None: None
            assert fussy(4, 4) == "素食MIX", "平常:長成前餵 5 次、長成後再補 1 次"
            week("money", task("出貨2隻160kg以上的豬", 0, 2), at="2026-12-30 09:01")
            pick = lambda pigs, t=now, ok=lambda q: True: sorted(W.kg_picks("money", pigs, lambda q: foods, RT.PRICE, ok, t))
            herd = [pig(140, 6, 1), pig(152, 30, 2), pig(150, 30, 3), pig(158, -1, 4)]
            assert pick(herd) == [2, 3] and pick(herd, ok=lambda q: q["no"] != 2) == [3, 4], pick(herd)
            assert pick([pig(133, 14, 7)]) == [] and pick([pig(133, 14, 7)], dt.datetime(2027, 1, 1, 9)) == []
            hard = pig(140, 0, 8)                                                                        # 前三天嫌貴,快截止了就養
            hard["breed"]["grown_eta"] = "01-01 20:00"
            assert pick([hard]) == [] and pick([dict(hard, shippable=False)], dt.datetime(2027, 1, 1, 9)) == [8]

            # 巡場:BLUE 先買今天的份再狩獵;賺錢號要狩獵的週任務一輪一次
            order = []

            def run_py(c, args, timeout=900):
                if args[0] == "buy.py":
                    order.append("買" + args[args.index("--grade") + 1])
                    return 0, "進貨 C級 第 1 頭 OK(小屋 7 頭)\n現況:\n點數 8900\n"
                return 0, "現況:\n點數 8000\n"
            H.run_py, H.record, H.strategy.get = run_py, lambda *a, **k: None, lambda a: dict(buy_grade="A", reserve_pt=0)
            H.run_hunt = lambda c, o, did, need: (order.append(f"獵{o['field']}{c['name']}"), (True, 0, True))[1]
            H.test_pick, H.hunt_plan_lines, H.stock_order_lines = lambda *a: None, lambda x: [], lambda x: []
            hunt_daily.event_option, hunt_daily.backfill, hunt_daily.kept_since = lambda *a: None, lambda a: [], lambda *a: set()
            hunt_daily.mission_option = lambda acc, pt, own=(): dict(field="草原", btn="NORMAL")
            stock_plan.rank = lambda acc, pt, hunted, own: ([dict(kind="hunt", btn="SPECIAL", field="歐洲", rc="0")], None)
            stock_plan.best_buy = lambda o: dict(grade="C")
            todo, real = [2], W.due
            W.due = lambda acc, kind, t=None: kind == dict(blue="buy", money="hunt")[acc] and (todo.__setitem__(0, todo[0] - 1), todo[0] >= 0)[1]

            def go(money, pen_n):
                order.clear()
                st = {"equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00", "放牧場": True, "廣場上限": 6}}
                with contextlib.redirect_stdout(io.StringIO()):
                    H.auto_steps(money, H.cfg(money), "現況:\n點數 9000\n", st, pen_n, [], [], auto=True, fed=[])
                return list(order)
            try:
                assert go(False, 4) == ["買C", "買C", "獵歐洲BLUE"], order
                todo[0] = 1
                assert go(True, 5) == ["獵草原賺錢號", "買A"], order
                assert go(True, 5) == ["買A", "買A"] or order == ["買A"], order
            finally:
                W.due = real
        finally:
            for o, k, v in keep:
                setattr(o, k, v)
    return "母豬、進貨、狩獵、160kg 都照還差的做"


TESTS = dict(compile=t_compile, names=t_names, adb=t_adb, json=t_json, pages=t_pages, lock=t_lock, hourly=t_hourly, notify=t_notify, guard=t_guard, hunt=t_hunt, event=t_event, dates=t_dates, board=t_board, tell=t_tell, plan=t_plan, stamps=t_stamps, evrun=t_evrun, auction=t_auction, medal=t_medal, scan=t_scan, feed=t_feed, meal=t_meal, user=t_user, buy=t_buy, first=t_first, pics=t_pics, codex=t_codex, ticks=t_ticks, pull=t_pull, hunger=t_hunger, table=t_table, layout=t_layout, breeds=t_breeds, times=t_times, breed=t_breed, weekly=t_weekly, heavy=t_heavy, boar=t_boar, ship=t_ship, sows=t_sows)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    import event_board, event_dates, event_plan, event_tell
    tmp = event_plan.HERE = tempfile.mkdtemp()      # 在正式資料夾跑也不讀、不寫真的活動紀錄
    event_board.STATE, event_dates.STATE, event_tell.STATE = (os.path.join(tmp, x) for x in ("event_board.json", "event_list.json", "event_told.json"))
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

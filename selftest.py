r"""不碰遊戲的自我檢查(約 20 秒):改完程式先跑,deploy.py go 也會跑。全部通過 → 回傳 0。

  python selftest.py          全部
  python selftest.py 名稱 …   只跑某幾項(compile adb json pages lock hourly notify guard hunt auction)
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

            def case(name, runs, wakes=0, lines=1, mode=None, ensure=0, before=None):
                nonlocal cases
                q, out = list(runs), (sys.stdout, sys.stderr)
                woke.clear()
                if before:
                    before()
                H.T0, H.start, H.run_py = time.time(), (lambda m, auto=False: q.pop(0)), (lambda c, a, timeout=900: (ensure, ""))
                n = len(open(hist, encoding="utf-8").readlines())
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
    import hunt_daily as HD
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.json")
        HD.save_json(p, {"豬": 1})
        assert json.load(open(p, encoding="utf-8")) == {"豬": 1} and os.listdir(d) == ["a.json"]
    return "狩獵紀錄寫檔"


def t_auction():
    """拍賣提醒:使用者得標後,按掉結果視窗會跳到豬豬廣場,要自己走回拍賣頁(2026-12-28 漏看過)。"""
    import numpy as np
    import auction_weight as W
    import clean as C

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


TESTS = dict(compile=t_compile, adb=t_adb, json=t_json, pages=t_pages, lock=t_lock, hourly=t_hourly, notify=t_notify, guard=t_guard, hunt=t_hunt, auction=t_auction)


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

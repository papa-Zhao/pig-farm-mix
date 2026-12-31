r"""遊戲開太久會自己當掉 → 巡場開頭檢查,太久就先重開、當掉了就自動開回小屋(2026-12-22)。

原因:廣告被擋掉後遊戲一直重試,每次漏一筆資源(約 670 筆/小時),到 51200 筆系統就把遊戲關掉
     (賺錢號 12-22 14:07 連開 75 小時當掉)。擋廣告不能關,所以改成當掉之前先重開,歸零重算。

用法(在養豬場資料夾):
    python game_guard.py [money]             只看:開了幾小時、設定、會不會重開(不動遊戲)
    python game_guard.py [money] --restart   現在就重開一次(自己建/刪 lock;有別人的 lock 就不做;有新版本還沒更新時不做,除非加 --force)
    python game_guard.py --on / --off        自動重開 開 / 關(兩帳號一起;關掉時模擬器沒開也不會自己開)
hourly.py 每輪在 routine.py 之前呼叫 ensure()(lock 已經是巡場自己的,所以不會撞到狩獵或週任務)。

模擬器整個沒開(當機、被關掉)→ 用 MuMu 自己的命令列開起來再開遊戲(2026-12-28,boot())。

設定 game_guard.json:auto = 有沒有啟用;max_hours = 開滿幾小時就在下一輪重開;
     hard_hours = 畫面不在小屋(可能使用者正在用)時先不重開,最晚到幾小時還是要重開。
安全:只會 force-stop / 開啟這一個遊戲;只點標題「開始」、公告 ×、「不好」、內容是領獎/公告的 OK、
     「有 N MB 的更新數據,你要下載嗎?」的「好」(2026-12-25 使用者同意)。
     出現登入、驗證、維護、帳號名稱不對 → 停手、存截圖、交給 AI,不亂點。24 小時內最多重開 MAX_PER_DAY 次。

強制更新(2026-12-29):遊戲出新版後,一重開就只剩「有新版本,請更新 [去商店]」,只有使用者能更新。
     第一次看到 → 叫醒 AI 通知使用者一次;之後每輪只記「等使用者更新遊戲」,不碰畫面、不再叫醒。
     另一台還在遊戲裡 → 更新前不重開(重開就進不去了)。裝了新版(versionCode 變大)下一輪自己接手。
"""
import json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
PKG, ACT = "jp.j_o_e.NewPigCnt", "jp.j_o_e.NewPigCnt/.NewPigCntActivity"
CONF = os.path.join(HERE, "game_guard.json")
STATE = os.path.join(HERE, "game_guard_state.json")
DEFAULT = {"auto": False, "max_hours": 48, "hard_hours": 66}
MAX_PER_DAY = 3
START_XY = (450, 1250)                    # 標題畫面「開始」(900x1600)
ENTER_WAIT = 150                          # 秒:從啟動到回小屋最多等多久(實測約 20 秒)
MUMU = r"C:\Program Files\Netease\MuMuPlayer\nx_main\MuMuManager.exe"
BOOT_WAIT, BOOT_REST = 240, 15            # 秒:開模擬器最多等多久;Android 開好後再等一下才開遊戲
BAD = ("登入", "驗證", "密碼", "更新", "維護", "儲值", "購買", "評價")      # 視窗有這些字就不點
STORE = "停在「有新版本,請更新」"           # enter() 看到強制更新的說明文字
STORE_HOW = {"blue": "在 BLUE 模擬器按「去商店」→ 更新", "money": "在賺錢號模擬器按「去商店」→ 更新"}      # 兩台的商店都有登入(2026-12-29 使用者自己更新過)
GOOD = ("獲得", "獎勵", "贈", "領取", "登入獎勵", "公告", "活動", "恭喜")    # 只有 OK 的視窗要有這些字才點


def conf():
    try:
        return {**DEFAULT, **json.load(open(CONF, encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(DEFAULT)


def etime_sec(s):
    """ps 的 ETIME:[[日-]時:]分:秒 → 秒。"""
    d, _, t = s.strip().rpartition("-")
    v = 0
    for x in t.split(":"):
        v = v * 60 + int(x)
    return v + int(d or 0) * 86400


def parse_ps(text):
    """ps 輸出 → 遊戲開了幾秒;沒在跑 → None。"""
    for line in text.splitlines():
        m = re.match(r"\s*([\d:-]+)\s+(\S+)\s*$", line)
        if m and m.group(2) == PKG:
            return etime_sec(m.group(1))
    return None


def plan(up, front, on_pen, cf, recent):
    """決定要做什麼(純邏輯,離線測試用)。up = 開了幾秒(None = 沒在跑)、front = 遊戲在最上層、
    on_pen = 畫面是乾淨的豬豬小屋、recent = 24 小時內重開過幾次。回傳 (動作, 原因);動作:ok / restart / open / fail。"""
    h = (up or 0) / 3600
    if up is not None and front and h < cf["max_hours"]:
        return "ok", ""
    if up is None or not front:
        why = "遊戲沒開(可能當掉了)" if up is None else "遊戲不在最上層"
        if not cf["auto"]:
            return "ok", why + ",自動重開沒啟用"
        if recent >= MAX_PER_DAY:
            return "fail", f"{why},24 小時內已經重開 {recent} 次,不再自動開"
        return "open", why
    if not cf["auto"]:
        return "ok", f"遊戲已連開 {h:.0f} 小時,約 75 小時會當掉,自動重開沒啟用"
    if recent >= MAX_PER_DAY:
        return "ok", f"遊戲已連開 {h:.0f} 小時,但 24 小時內已經重開 {recent} 次,先不重開"
    if not on_pen and h < cf["hard_hours"]:
        return "ok", f"遊戲已連開 {h:.0f} 小時,畫面不在小屋(可能有人在用),下一輪再重開"
    return "restart", f"遊戲已連開 {h:.0f} 小時"


# ---------- 遊戲 ----------
DEVICES = {"blue": "127.0.0.1:16384", "money": "127.0.0.1:16416"}


def _c():
    """clean.py(截圖、點擊、關視窗)+ 它要的樣板。"""
    import clean as C
    for k, f in (("TPL_TAB", "tab_pen.png"), ("TPL_NO", "btn_no.png"), ("TPL_PANEL", "panel_time.png")):
        if getattr(C, k) is None:
            setattr(C, k, C.imread(os.path.join(C.TPL, f)))
    return C


def uptime():
    """遊戲開了幾秒;沒在跑 → None;連不上模擬器 → RuntimeError。"""
    C = _c()
    for _ in range(3):
        r = C.adb("shell", "ps -A -o ETIME,NAME; echo PS_END")
        t = r.stdout.decode("utf-8", "ignore")
        if "PS_END" in t and "ETIME" in t.upper().replace("ELAPSED", "ETIME"):
            return parse_ps(t)
        C.adb("connect", C.DEVICE)
        time.sleep(2)
    raise RuntimeError("連不上模擬器")


def version():
    """裝著的遊戲版本(versionCode,例如 18.2 版 = 207);讀不到 → None。"""
    t = _c().adb("shell", f"dumpsys package {PKG} | grep -m1 versionCode").stdout.decode("utf-8", "ignore")
    m = re.search(r"versionCode=(\d+)", t)
    return int(m.group(1)) if m else None


def in_front():
    t = _c().adb("shell", "dumpsys activity activities | grep -E 'ResumedActivity'").stdout.decode("utf-8", "ignore")
    return PKG in t


def on_title(img):
    """標題畫面(黃色「開始」鈕)。樣板是 270x480 的畫面裁的,所以先縮小再比。"""
    import cv2
    C = _c()
    t = C.imread(os.path.join(C.TPL, "title_start.png"))
    small = cv2.resize(img, (270, 480), interpolation=cv2.INTER_AREA)
    return cv2.minMaxLoc(cv2.matchTemplate(small[330:420], t, cv2.TM_CCOEFF_NORMED))[1] >= 0.85


def ocr_text(img):
    C = _c()
    tmp = os.path.join(os.environ.get("TEMP", HERE), "game_guard_ocr" + C._SUFFIX + ".png")
    C.imwrite(tmp, img)
    r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        os.path.join(HERE, "ocr_boxes.ps1"), "-img", tmp], capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = [ln.split("\t", 1)[1] for ln in r.stdout.decode("utf-8-sig", "ignore").splitlines() if "\t" in ln]
    return re.sub(r"\s+", "", "|".join(out))


def name_ok(img, money):
    """左上角帳號名稱。讀不到 → None(不擋),讀到別的名字 → False。"""
    import cv2
    t = ocr_text(cv2.resize(img[18:72, 195:470], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)).lower()
    if not re.search(r"[a-z]{3,}", t):
        return None
    return ("money" in t) if money else ("blue" in t)


def enter(money, wait=ENTER_WAIT):
    """從啟動畫面一路點到乾淨的豬豬小屋。回傳 (成功?, 說明, 看到的獎勵視窗文字[])。"""
    C = _c()
    end, taps, seen = time.time() + wait, 0, []
    while time.time() < end:
        img = C.screen()
        if img is None:
            time.sleep(2); continue
        if C.store_update(img):
            return False, STORE, seen
        if C.pen_tab(img):
            if C.popup(img) is not None:
                seen.append(ocr_text(img)[:120])
                shot(C, img, f"login{len(seen)}")
                if not C.dismiss(img):
                    return False, "進到小屋但視窗關不掉", seen
                continue
            time.sleep(1.5)                       # 剛進來,再看一張確定沒有慢半拍的視窗
            img = C.screen()
            if img is not None and C.pen_tab(img) and C.popup(img) is None:
                if name_ok(img, money) is False:
                    shot(C, img, "wrongname")
                    return False, "帳號名稱不對,停手", seen
                return True, "回到小屋", seen
            continue
        if on_title(img):
            if taps >= 4:
                return False, "一直停在標題畫面(點「開始」沒反應)", seen
            C.tap(*START_XY)
            taps += 1
            time.sleep(4)
            continue
        p = C.popup(img)
        if p and p[0] in ("x", "no", "update", "data"):
            C.dismiss(img)
            continue
        import cv2
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, C.TPL_OK, cv2.TM_CCOEFF_NORMED))
        if v >= 0.85:                             # 只有 OK 的視窗:看內容才決定要不要點
            t = ocr_text(img)
            seen.append(t[:120])
            path = shot(C, img, f"login{len(seen)}")
            if any(w in t.replace("登入獎勵", "") for w in BAD) or not any(w in t for w in GOOD):
                return False, f"開啟時跳出沒看過的視窗,沒有點(截圖 {path}):{t[:60]}", seen
            C.tap(loc[0] + C.TPL_OK.shape[1] // 2, loc[1] + C.TPL_OK.shape[0] // 2)
        time.sleep(1.5)
    img = C.screen()
    return False, f"{wait} 秒內沒回到小屋(截圖 {shot(C, img, 'fail') if img is not None else '截不到'})", seen


def shot(C, img, name):
    path = os.path.join(HERE, "captures", f"guard{C._SUFFIX}_{name}.png")
    C.imwrite(path, img)
    return path


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)


def store_pending(who):
    """這台正在等使用者更新遊戲 → 從什麼時候開始(字串);沒有 → None。只讀狀態檔,不碰遊戲(週任務、拍賣、健康檢查用)。"""
    return (load_state().get("store", {}).get(who) or {}).get("since")


def outdated(code):
    """這個版本已經有哪一台看過「有新版本,請更新」→ 什麼時候看到的;沒有 → None。"""
    return next((x["since"] for x in load_state().get("store", {}).values() if code and code <= x["code"]), None)


def store_seen(who, code):
    """停在強制更新畫面。這一版第一次看到 → fail(叫醒 AI 通知使用者);之後 → wait(安靜等)。"""
    st = load_state()
    old = st.get("store", {}).get(who)
    if not old or (code and code > old["code"]):
        st.setdefault("store", {})[who] = old = dict(code=code or 0, since=time.strftime("%Y-%m-%d %H:%M"))
        save_state(st)
        return dict(msgs=[], done=None, fail=f"遊戲強制更新(畫面只有「有新版本,請更新 [去商店]」),只有使用者能更新:{STORE_HOW[who]}。"
                                             "不要點畫面、不要重跑 hourly.py,只要通知使用者;更新完下一輪巡場會自己接手")
    return dict(msgs=[], done=None, fail=None, wait=f"等使用者更新遊戲({old['since'][5:]} 起停在「有新版本,請更新」)")


def recent(who):
    return sum(1 for t in load_state().get(who, []) if time.time() - t < 86400)


def note(who):
    st = load_state()
    st[who] = [t for t in st.get(who, []) if time.time() - t < 7 * 86400] + [int(time.time())]
    save_state(st)


def vm(who, *cmd):
    """MuMu 命令列(編號 = (連接埠 − 16384) ÷ 32)。回傳它的 JSON;沒裝、讀不懂 → {}。"""
    i = str((int(DEVICES[who].rsplit(":", 1)[1]) - 16384) // 32)
    try:
        r = subprocess.run([MUMU, cmd[0], "-v", i, *cmd[1:]], capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        d = json.loads(r.stdout.decode("utf-8", "replace"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def root(dev):
    """剛開好的模擬器 adb 還不是 root,讀不到遊戲記憶體(12-23 停電後第一次就讀失敗)。指令常會卡住,逾時也照樣往下重連。"""
    for a in (["-s", dev, "root"], ["disconnect", dev], ["connect", dev]):
        try:
            subprocess.run([_c().ADB, *a], capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            pass
        time.sleep(3)


def boot(who):
    """模擬器沒開 → 開起來,等 Android 開好。本來就開著、或查不到 → None;有動手 → (成功?, 說明)。只開,不關也不重開模擬器。"""
    if vm(who, "info").get("is_process_started") is not False:
        return None
    if recent(who) >= MAX_PER_DAY:
        return False, f"模擬器沒開,24 小時內已經開過 {recent(who)} 次,不再自動開"
    t0 = time.time()
    vm(who, "control", "launch")
    while time.time() - t0 < BOOT_WAIT:
        time.sleep(5)
        if vm(who, "info").get("is_android_started"):
            time.sleep(BOOT_REST)
            root(DEVICES[who])
            return True, f"模擬器沒開 → 開好了({time.time() - t0:.0f} 秒)"
    note(who)                                     # 成功的由後面的 reopen 記
    return False, f"模擬器沒開,自動開了 {BOOT_WAIT} 秒還沒好"


def reopen(money, stop):
    """stop=True 先關掉再開。回傳 (成功?, 說明, 視窗文字[])。"""
    C = _c()
    note("money" if money else "blue")
    if stop:
        C.adb("shell", "am", "force-stop", PKG)
        time.sleep(2)
    C.adb("shell", "am", "start", "-n", ACT)
    time.sleep(5)
    return enter(money)


def ensure(money):
    """巡場開頭用。回傳 dict(msgs=[要印的], done=做了什麼(寫進紀錄)或 None, fail=要叫 AI 的原因或 None);
    有 wait = 等使用者更新遊戲,這一輪不要巡。"""
    who = "money" if money else "blue"
    cf = conf()
    try:
        C = _c()
        if C.DEVICE != DEVICES[who]:              # 2026-12-22:賺錢號巡場曾連到 BLUE 的模擬器 → 帳號和裝置不合就什麼都不做
            return dict(msgs=[f"遊戲開多久的檢查略過:連到的是 {C.DEVICE},不是{'賺錢號' if money else ' BLUE '}的 {DEVICES[who]}"],
                        done=None, fail=None)
        b = boot(who) if cf["auto"] else None     # 自動重開關掉時(--off),模擬器也不自己開
        if b and not b[0]:
            return dict(msgs=[], done=None, fail=b[1])
        up = uptime()
        img = C.screen() if up is not None else None
        front, code, new = up is not None and in_front(), version(), []
        if img is not None and front and C.store_update(img):
            return store_seen(who, code)
        if store_pending(who):
            st = load_state()
            if code and code > st["store"][who]["code"]:       # 使用者更新好了 → 照平常開回來(今天重開過幾次不算)
                new = [f"遊戲已更新(版本 {st['store'][who]['code']} → {code})"]
                st[who] = []
            elif not (front and img is not None and C.pen_tab(img)):
                return store_seen(who, code)                   # 還沒更新(使用者可能正在商店裡按)→ 不要把遊戲叫到前面來
            st["store"].pop(who)                               # 沒更新卻已經在小屋(舊版又能用了)也一樣解除
            save_state(st)
        clean_pen = img is not None and C.pen_tab(img) and C.popup(img) is None
        act, why = plan(up, front, clean_pen, cf, recent(who))
        if act == "restart" and (since := outdated(code)):
            return dict(msgs=[f"{why},但有新版本還沒更新({since[5:]} 起):重開會停在更新畫面 → 更新前先不重開"], done=None, fail=None)
        if act == "ok" and up is not None and img is not None and (on_title(img) or C.update_yes(img) or (C.popup(img) or ("",))[0] == "data"):
            ok, how, seen = enter(money)          # 2026-12-25:停在標題或資料更新視窗 → 直接點進小屋,不用再重開
            if how == STORE:
                return store_seen(who, code)
            return dict(msgs=new + [f"遊戲停在標題/資料更新畫面 → {how}"] + [f"開啟時的視窗:{t}" for t in seen],
                        done="從標題畫面回到小屋" if ok else None, fail=None if ok else f"遊戲停在標題畫面,進不去:{how}")
        if act == "ok":
            return dict(msgs=new + ([why] if why else []), done=None, fail=None)
        if act == "fail":
            return dict(msgs=[], done=None, fail=why)
        ok, how, seen = reopen(money, act == "restart")
        if how == STORE:
            return store_seen(who, code)
        msgs = new + ([b[1]] if b else []) + [f"{why} → 重開遊戲:{how}"] + [f"開啟時的視窗:{t}" for t in seen]
        return dict(msgs=msgs, done=f"重開遊戲({'模擬器沒開' if b else why})" if ok else None, fail=None if ok else f"{why},重開沒成功:{how}")
    except Exception as e:                        # noqa: BLE001  檢查失敗不能擋住巡場
        return dict(msgs=[f"遊戲開多久的檢查沒做成:{e}"], done=None, fail=None)


def refresh(money, opened):
    """期間限定狩獵場開了(opened)、地圖上卻找不到:遊戲是開場前打開的 → 重開一次,讓它重新讀活動資料(2026-12-29,hourly.py 用自己的 lock 呼叫)。
    回傳 (回到小屋了?, 說明);開場後才打開的、不能重開 → None。"""
    who, up = "money" if money else "blue", uptime()
    if _c().DEVICE != DEVICES[who] or up is None or time.time() - up >= opened.timestamp() or not conf()["auto"]:
        return None
    return None if recent(who) >= MAX_PER_DAY or outdated(version()) else reopen(money, True)[:2]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if "--on" in a or "--off" in a:
        cf = conf()
        cf["auto"] = "--on" in a
        json.dump(cf, open(CONF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("自動重開:" + ("開" if cf["auto"] else "關"), cf)
        return 0
    money = "money" in a
    if money:
        os.environ["MUMU_DEV"] = "127.0.0.1:16416"
    else:
        os.environ.pop("MUMU_DEV", None)
    C = _c()
    up, cf = uptime(), conf()
    print(("賺錢號" if money else "BLUE") + (f" 遊戲開了 {up / 3600:.1f} 小時" if up is not None else " 遊戲沒開"), cf,
          "24 小時內重開", recent("money" if money else "blue"), "次")
    if since := store_pending("money" if money else "blue"):
        print(f"等使用者更新遊戲({since} 起):{STORE_HOW['money' if money else 'blue']}")
    if "--restart" not in a:
        return 0
    if outdated(version()) and "--force" not in a:
        print("有新版本還沒更新:重開會停在更新畫面,進不去。真的要重開加 --force")
        return 1
    if os.path.exists(C.LOCK) and time.time() - os.path.getmtime(C.LOCK) < C.LOCK_FRESH:
        print("遊戲使用中:", open(C.LOCK, encoding="utf-8").read())
        return 1
    mine = "重開遊戲(自動)"
    open(C.LOCK, "w", encoding="utf-8").write(mine)
    try:
        ok, how, seen = reopen(money, up is not None)
        print(("成功:" if ok else "失敗:") + how, *seen, sep="\n  ")
        return 0 if ok else 2
    finally:
        if os.path.exists(C.LOCK) and open(C.LOCK, encoding="utf-8").read() == mine:
            os.remove(C.LOCK)


if __name__ == "__main__":
    sys.exit(main())

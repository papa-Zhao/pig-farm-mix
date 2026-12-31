r"""養豬場MIX 自動清便便(不用 AI,透過 ADB 截圖 + 樣板比對)

用法:
    清便便.bat                  # 手動啟動;2026-12-14 起停用,便便改由掃除機處理(sweeper.py),舊排程 pig-clean-* 已刪
                                # 每 60 秒檢查一次,看到便便就點掉
    python clean.py --once      # 只檢查一次就結束
    python clean.py --dry-run   # 只找便便、不點,把標出結果的圖存到 debug\clean_dry.png
    python clean.py --capture   # 只存目前畫面到 captures\(調整顏色範圍用)
    python clean.py --once --ignore-lock   # AI 每小時巡場收尾時用(不理會 busy.lock)
執行中在這個視窗按 q 或 Ctrl+C 停止。

和其他程式輪流使用遊戲:
- busy.lock 存在(而且 30 分鐘內更新過)= 有人正在用遊戲(AI 巡場、hunt.py),這一輪跳過。
- pause_clean 存在 = 暫停清便便(例如要刻意養出「病豬」時)。刪掉就恢復。
只在「豬豬小屋」分頁、而且沒有跳出視窗時才會點,其他畫面一律不動。
2026-12-09:看到有「不好」按鈕的對話框會自動點「不好」(絕不點「好」,唯一例外:遊戲資料更新,2026-12-25);在小屋分頁看到豬資料面板會點天空關掉。
每點一下便便都檢查一次,避免點到面板上的「看影片就可以獲得養成提示」。
還是連續 5 輪點了沒效果 → 存截圖到 debug\stuck_*.png、建立 clean_stuck、停止點擊,等巡場處理。
"""
import argparse, msvcrt, os, random, subprocess, time
import cv2
import numpy as np

from adb_path import ADB

DEVICE = os.environ.get("MUMU_DEV", "127.0.0.1:16384")   # MuMu BLUE;賺錢號巡場設 MUMU_DEV=127.0.0.1:16416
INTERVAL = 60            # 幾秒檢查一次
LOCK_FRESH = 30 * 60     # busy.lock 多久沒更新就當作是殘留檔(程式當掉沒刪)
PEN = (0, 640, 900, 1200)   # 小屋地面範圍 x0, y0, x1, y1(900x1600 座標),下緣到柵欄
# 便便會一直變形(動畫),所以不用樣板,改用顏色找「實心的深咖啡色塊」(實測):
# 便便 H 10~16、S 130~181、V 103~165;地面 V 185~195;柵欄木板 V 171;豬的輪廓線很細,會被 MORPH_OPEN 去掉
POOP_HSV = ((4, 100, 85), (17, 255, 168))
FENCE_POSTS = ((0, 55), (283, 341), (571, 626), (845, 900))   # 柵欄柱子(y 1155~1200)顏色和便便一樣,要排除
POOP_MIN_AREA = 600      # 一坨便便約 2500~3000 px
MAX_TAPS = 12            # 每輪最多點幾下,避免認錯時一直亂點

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "templates")
# 兩個模擬器各自一套(2026-12-09):BLUE 用 busy.lock / pause_clean,賺錢號用 busy_money.lock / pause_clean_money
_SUFFIX = "" if DEVICE == "127.0.0.1:16384" else "_money"
LOCK = os.path.join(HERE, "busy.lock" if not _SUFFIX else "busy_money.lock")
PAUSE = os.path.join(HERE, "pause_clean" + _SUFFIX)
LOG = os.path.join(HERE, "logs", f"clean{_SUFFIX}.log")
ALIVE = os.path.join(HERE, "logs", f"clean{_SUFFIX}.alive")
# 2026-12-09 06:15 事故:遊戲開著「要看影片獲得養成提示嗎?」對話框,on_pen 沒認出來,
# clean.py 40 分鐘一直盲點(「點了 N 坨,剩下 N 坨」)。連續 STUCK_ROUNDS 輪點了卻一坨都沒少
# → 存截圖、寫 clean_stuck 旗標、停止點擊(不盲點對話框,免得點到「好」播廣告),等巡場處理後刪旗標。
STUCK = os.path.join(HERE, "clean_stuck" + _SUFFIX)
STUCK_ROUNDS = 5
no_progress = 0


def log(msg):
    line = time.strftime("%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def imread(path):
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def imwrite(path, img):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imencode(".png", img)[1].tofile(path)


def adb(*args, **kw):
    return subprocess.run([ADB, "-s", DEVICE, *args], capture_output=True, timeout=20, **kw)


def screen():
    raw = adb("exec-out", "screencap", "-p").stdout
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
    if img is None:
        return None
    if img.shape[:2] != (1600, 900):
        img = cv2.resize(img, (900, 1600))
    return img


def tap(x, y):
    adb("shell", "input", "tap", str(int(x + random.randint(-5, 5))), str(int(y + random.randint(-5, 5))))


IGNORE_LOCK = False      # --ignore-lock:AI 巡場自己在收尾時呼叫,不理會 busy.lock
USE_MEM = True           # 2026-12-09 起優先從遊戲記憶體讀便便位置(mumu_poop.py,唯讀);失敗才用顏色。--color 關掉
import mumu_poop


def busy():
    if os.path.exists(PAUSE):
        return "pause_clean 存在,暫停中"
    if not IGNORE_LOCK and os.path.exists(STUCK):
        return f"{os.path.basename(STUCK)} 存在(點了沒效果,畫面可能有對話框),等巡場處理"
    if not IGNORE_LOCK and os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < LOCK_FRESH:
        try:
            who = open(LOCK, encoding="utf-8").read().strip()
        except OSError:
            who = "?"
        return f"遊戲使用中({who})"
    return None


TPL_TAB = None


def pen_tab(img):
    return cv2.minMaxLoc(cv2.matchTemplate(img[150:260, 200:480], TPL_TAB, cv2.TM_CCOEFF_NORMED))[1] >= 0.9


TABS = {"plaza": ("tab_plaza.png", 425, 700), "codex": ("tab_codex.png", 650, 900)}   # 選中(黃字)的分頁標籤
_TAB_TPL = {}


def tab_on(img, name):
    """目前選中的是不是 豬豬廣場("plaza")/ 豬豬圖鑑("codex")分頁(2026-12-22;實測選中 1.00、沒選中 0.68)。"""
    f, x0, x1 = TABS[name]
    if name not in _TAB_TPL:
        _TAB_TPL[name] = imread(os.path.join(TPL, f))
    return cv2.minMaxLoc(cv2.matchTemplate(img[150:260, x0:x1], _TAB_TPL[name], cv2.TM_CCOEFF_NORMED))[1] >= 0.9


def on_pen(img, tab):
    """在「豬豬小屋」分頁、沒有跳出視窗(跳出視窗時背景會變暗)。"""
    if not pen_tab(img):
        return False
    x0, y0, x1, y1 = PEN
    return img[y0:y1, x0:x1].mean() > 110


TPL_NO = TPL_PANEL = None   # main() 載入:不好 按鈕、豬資料面板的「養成時間」標籤(2026-12-09 從 MuMu 截圖裁的)
CLOSE_PANEL = (450, 400)   # 豬資料面板外的天空:點了關掉面板


TPL_X = None               # templates\btn_x.png:全螢幕公告頁右上角的 X
TPL_OK = None              # 只有一個「OK」的通知視窗(升級到等級N、可以拍賣了…);2026-12-09 它擋住餵食和清便便


TPL_WON = None              # 打開拍賣時跳出的「競拍成功的小豬正在等待進貨」紅字;按 OK 只是關掉,豬會自己進小屋
WON_OK = (450, 1209)        # 那個視窗的 OK


TPL_UPD = None              # 「有 N MB 的更新數據 / 你要下載嗎?」兩行字(不含數字)+「好」按鈕


def update_yes(img):
    """遊戲自己的「有 N MB 的更新數據,你要下載嗎?」→ 「好」的座標;不是這個視窗 → None。
    2026-12-25(使用者同意自動按):重開後跳出,按「不好」會退回標題,永遠進不了遊戲。兩行字都要對上才算。"""
    global TPL_UPD
    if TPL_UPD is None:
        TPL_UPD = [imread(os.path.join(TPL, f)) for f in ("update_data.png", "update_ask.png", "btn_yes.png")]
    at = []
    for t in TPL_UPD:
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[600:1000], t, cv2.TM_CCOEFF_NORMED))
        if v < 0.85:
            return None
        at.append((loc[0] + t.shape[1] // 2, 600 + loc[1] + t.shape[0] // 2))
    return at[2] if at[2][0] < 450 else None      # 「好」一定在左半邊,免得對到「不好」


TPL_STORE = None            # 「有新版本 / 請更新 / 去商店」視窗中間那塊


def store_update(img):
    """畫面是「有新版本 請更新 [去商店]」= 遊戲強制更新,不更新進不去(2026-12-29,18.2 版第一次遇到)。
    只有使用者能去商店更新 → 程式只認得它,絕不點。"""
    global TPL_STORE
    if TPL_STORE is None:
        TPL_STORE = imread(os.path.join(TPL, "store_update.png"))
    return cv2.minMaxLoc(cv2.matchTemplate(img[560:1010, 250:650], TPL_STORE, cv2.TM_CCOEFF_NORMED))[1] >= 0.9


TPL_DATA = None             # 「有更新數據 / 將返回標題畫面」那兩行字


def data_changed(img):
    """遊戲開著時資料換版(2026-01-01 跨年第一次遇到):蓋掉分頁列,只有 OK;按了回標題畫面(game_guard 接手)。"""
    global TPL_DATA
    if TPL_DATA is None:
        TPL_DATA = imread(os.path.join(TPL, "data_changed.png"))
    return cv2.minMaxLoc(cv2.matchTemplate(img[560:900, 250:650], TPL_DATA, cv2.TM_CCOEFF_NORMED))[1] >= 0.9


def popup(img):
    """回傳 ("update", x, y) = 遊戲資料更新的對話框(座標是「好」);("no", x, y) = 有「不好」按鈕的對話框;("panel", x, y) = 豬資料面板開著;
    ("data", x, y) = 「有更新數據,將返回標題畫面」的 OK;
    ("ok", x, y) = 只有 OK 的通知視窗;None = 都沒有。
    豬資料面板開著時小屋背景不會變暗,on_pen 認不出來,所以要另外找。"""
    global TPL_OK, TPL_X, TPL_WON
    if TPL_OK is None:
        TPL_OK = imread(os.path.join(TPL, "btn_ok.png"))
    if TPL_X is None:
        TPL_X = imread(os.path.join(TPL, "btn_x.png"))
    # 2026-12-15:點到小屋「活動即將開始」看板會跳出全螢幕公告頁(聖誕節活動),右上角有 X。
    # 公告頁不在小屋分頁(pen_tab 為假),所以放最前面、只比對右上角。
    ox, oy = 780, 20
    _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[oy:oy + 130, ox:900], TPL_X, cv2.TM_CCOEFF_NORMED))
    if v >= 0.9:
        return "x", ox + loc[0] + TPL_X.shape[1] // 2, oy + loc[1] + TPL_X.shape[0] // 2
    if data_changed(img):
        return "data", 450, 895
    # 2026-12-26:拍賣得標的通知蓋住整個畫面(X 和分頁都點不到),停在養殖中心分頁 → 下面的 OK 規則不會點,兩台巡場都卡住。
    # 養殖中心的其他 OK(狩獵結果等)還是不碰,所以只認這行紅字。
    if TPL_WON is None:
        TPL_WON = imread(os.path.join(TPL, "auction_won.png"))
    if cv2.minMaxLoc(cv2.matchTemplate(img[1090:1160, 210:690], TPL_WON, cv2.TM_CCOEFF_NORMED))[1] >= 0.9:
        return ("ok", *WON_OK)
    for kind, tpl in (("no", TPL_NO), ("panel", TPL_PANEL), ("ok", TPL_OK)):
        if tpl is None:
            continue
        # 只在豬豬小屋分頁關面板 / 點 OK,其他畫面(狩獵結果等)不亂點。
        # 2026-12-22:廣場的「租借的豬已經回來啦 OK」沒人關 → 切不回小屋,日報圖鑑連卡三天 → 廣場/圖鑑分頁也點 OK
        if kind in ("panel", "ok") and not pen_tab(img) and (
                kind == "panel" or not (tab_on(img, "plaza") or tab_on(img, "codex"))):
            continue
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED))
        if v >= 0.8:
            if kind == "no":
                yes = update_yes(img)
                if yes:
                    return ("update", *yes)
            return kind, loc[0] + tpl.shape[1] // 2, loc[1] + tpl.shape[0] // 2
    return None


def dismiss(img):
    """關掉對話框(點 不好;只有遊戲資料更新才點 好)和豬資料面板。成功回傳 True。"""
    for _ in range(4):
        p = popup(img)
        if p is None:
            return True
        kind, x, y = p
        if kind == "no":
            log("關掉對話框(點 不好)")
            adb("shell", "input", "tap", str(x), str(y))
        elif kind == "update":
            log("遊戲資料更新(點 好 下載)")
            adb("shell", "input", "tap", str(x), str(y))
            time.sleep(4)
        elif kind == "x":
            log("關掉活動公告頁(點 X)")
            adb("shell", "input", "tap", str(x), str(y))
        elif kind == "data":
            log("遊戲有更新數據,回標題畫面(點 OK)")
            adb("shell", "input", "tap", str(x), str(y))
            time.sleep(8)
        elif kind == "ok":
            log("關掉通知視窗(點 OK)")
            adb("shell", "input", "tap", str(x), str(y))
        else:
            log("關掉豬資料面板")
            adb("shell", "input", "tap", *map(str, CLOSE_PANEL))
        time.sleep(1.2)
        img = screen()
        if img is None:
            return False
    return popup(img) is None


TAB_XY = {"pen": (335, 205), "plaza": (560, 205), "codex": (785, 205)}


def goto_tab(name, tries=5, wait=2.3):
    """切到分頁("pen" / "plaza" / "codex"),蓋住畫面的通知、公告先關掉。成功回傳乾淨的截圖,失敗 None。
    2026-12-22:rank_info / codex_sync / codex_scan / plaza 共用;呼叫端要先載入 TPL_TAB、TPL_NO、TPL_PANEL。"""
    for _ in range(tries):
        tap(*TAB_XY[name])
        time.sleep(wait)
        img = screen()
        if img is not None and popup(img) is not None:
            dismiss(img)
            img = screen()
        if img is not None and popup(img) is None and (pen_tab(img) if name == "pen" else tab_on(img, name)):
            return img
    return None


SKY_Y = 280             # 左右滑小屋用的高度(天空:沒有豬和便便,不會誤拖);2026-12-15 起小屋上方有「活動即將開始」看板(y≈325 起),滑 330 會點到看板跳公告,所以改 280(分頁列下緣 ≈245)
PAGE_SHIFT = 450         # 左頁相對右頁的螢幕位移 px
EDGE = 30                # 右頁座標 x 小於這個 = 要切到左頁才點得到


def shift_now(p, layer):
    return mumu_poop.S * mumu_poop.layer_x(p, layer)


def set_view(left, layer=None):
    """切到左頁(True)或右頁(False,平常畫面)。回傳目前位移 px:螢幕 x = 右頁座標 x + 位移。
    切左頁滑不動(小屋沒擴張到可滑動,或被視窗擋住)→ 不報錯,回傳實際位移,呼叫端用它算螢幕座標,
    超出畫面的就跳過。切不回右頁(卡在左頁)才丟 RuntimeError。"""
    p = mumu_poop.ensure_root()
    layer = layer or mumu_poop.pen_layer(p)     # 呼叫端已知道圖層就不用再掃記憶體(約 3 秒)
    if layer is None:
        return 0
    want = PAGE_SHIFT if left else 0
    for attempt in range(4):
        cur = shift_now(p, layer)
        if abs(cur - want) < 8:
            return cur
        if attempt == 3:
            break
        a, b = (100, 800) if left else (800, 100)
        adb("shell", "input", "swipe", str(a), str(SKY_Y), str(b), str(SKY_Y), "600")
        time.sleep(1.8)
    if left:
        return cur
    raise RuntimeError("小屋畫面切不回右頁")


def find_poop(img):
    """回傳 [(面積, 中心 x, 中心 y)],大的在前。"""
    m = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), *POOP_HSV)
    x0, y0, x1, y1 = PEN
    keep = np.zeros_like(m)
    keep[y0:y1, x0:x1] = 255
    for a, b in FENCE_POSTS:
        keep[1155:1200, a:b] = 0
    m = cv2.bitwise_and(m, keep)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, _, st, cent = cv2.connectedComponentsWithStats(m)
    found = [(int(st[i][4]), float(cent[i][0]), float(cent[i][1])) for i in range(1, n) if st[i][4] >= POOP_MIN_AREA]
    return sorted(found, reverse=True)


def round_once(tab, dry=False):
    with open(ALIVE, "w") as f:   # 心跳檔:巡場用它的修改時間判斷這台的清便便還活著
        f.write(time.strftime("%m-%d %H:%M:%S"))
    why = busy()
    if why:
        log("跳過:" + why)
        return
    img = screen()
    if img is None:
        log("截不到畫面,MuMu 有開嗎?")
        return
    if popup(img):
        if not dismiss(img):
            log("對話框/面板關不掉,這一輪跳過")
            return
        img = screen()
        if img is None:
            return
    if not on_pen(img, tab):
        return   # 不在小屋或有跳出視窗:不動
    # 2026-12-13:停在放牧場(分頁標籤也是「豬豬小屋」)→ 點左下牌子回小屋。走到這裡代表沒有巡場在用遊戲。
    try:
        import pasture   # 延後 import:pasture 自己 import clean,頂端 import 會循環
        if pasture.in_ranch(img):
            log("畫面停在放牧場,點牌子回小屋")
            tap(*pasture.SIGN_TO_PEN)
            time.sleep(2.5)
            return
    except Exception as e:   # noqa: BLE001
        log(f"放牧場偵測失敗({e}),照原流程")
    # 2026-12-09:以記憶體為準。顏色會把褐色豬臉誤判成便便,記憶體連被豬擋住的便便都找得到。
    # 只有讀記憶體失敗(例外)時才退回顏色。
    src, poops = "顏色", None
    if USE_MEM:
        try:
            poops, src = mem_poops(), "記憶體"
        except Exception as e:
            log(f"讀記憶體失敗({e}),改用顏色")
    if poops is None:
        poops = find_poop(img)
    if dry:
        out = img.copy()
        for s, x, y in poops:
            cv2.circle(out, (int(x), int(y)), 40, (0, 0, 255), 3)
            cv2.putText(out, str(s), (int(x) - 30, int(y) - 45), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        path = os.path.join(HERE, "debug", "clean_dry.png")
        imwrite(path, out)
        log(f"[dry-run] 找到 {len(poops)} 坨便便,標記圖存在 {path}")
        return
    if not poops:
        return
    closed = 0
    # 先清右頁的再清左頁的(少滑幾次),清完切回右頁。顏色模式只看得到目前畫面,不用位移。
    todo = sorted(poops[:MAX_TAPS], key=lambda t: t[1] < EDGE) if src == "記憶體" else poops[:MAX_TAPS]
    for _, x, y in todo:
        if busy():
            break
        shift = 0
        if src == "記憶體":
            try:
                shift = set_view(x < EDGE)
            except Exception as e:
                log(f"切頁失敗({e}),停止這一輪")
                return
        if not 0 <= x + shift <= 900:
            log(f"便便在畫面外(x={x:.0f},位移 {shift:.0f}),跳過")
            continue
        tap(x + shift, y)
        time.sleep(0.8)
        # 便便被豬擋住時會順便點開豬的資料面板(背景不變暗);不關掉的話下一下可能點到
        # 面板上的「看影片就可以獲得養成提示」(2026-12-09 兩次因此卡住)。每點一下都檢查。
        now = screen()
        if now is None:
            return
        if popup(now):
            closed += 1
            if not dismiss(now):
                log("點完跳出的面板/對話框關不掉,停止這一輪")
                return
        elif not on_pen(now, tab):
            log("點完畫面離開小屋,停止這一輪")
            return
    if src == "記憶體":
        try:
            set_view(False)
        except Exception as e:
            log(f"切回右頁失敗({e})")
    time.sleep(1)
    try:
        left = len(mem_poops()) if src == "記憶體" else len(find_poop(screen()))
    except Exception:
        left = -1
    extra = f",關掉 {closed} 個豬資料視窗" if closed else ""
    log(f"清便便({src}):點了 {min(len(poops), MAX_TAPS)} 坨,剩下 {left} 坨{extra}")
    global no_progress
    no_progress = no_progress + 1 if left >= len(poops) else 0
    if no_progress >= STUCK_ROUNDS:
        shot = os.path.join(HERE, "debug", time.strftime(f"stuck{_SUFFIX}_%m%d_%H%M%S.png"))
        now = screen()
        if now is not None:
            imwrite(shot, now)
        with open(STUCK, "w", encoding="utf-8") as f:
            f.write(time.strftime("%m-%d %H:%M:%S ") + f"連續 {no_progress} 輪點了便便都沒少,截圖 {shot}")
        log(f"⚠ 連續 {no_progress} 輪點了沒效果,畫面可能有對話框;已存 {shot},停止點擊直到 {os.path.basename(STUCK)} 被刪掉")
        no_progress = 0


def mem_poops():
    x0, y0, x1, y1 = PEN
    return [(0, x, y) for x, y in mumu_poop.poop_screen()
            if x0 - PAGE_SHIFT <= x <= x1 and y0 - 40 <= y <= y1 + 40]   # x < 0 = 左頁


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--capture", action="store_true")
    ap.add_argument("--ignore-lock", action="store_true")
    ap.add_argument("--color", action="store_true", help="不讀記憶體,只用顏色")
    args = ap.parse_args()
    global IGNORE_LOCK, USE_MEM
    IGNORE_LOCK = args.ignore_lock
    USE_MEM = not args.color

    subprocess.run([ADB, "connect", DEVICE], capture_output=True, timeout=20)
    if args.capture:
        img = screen()
        path = os.path.join(HERE, "captures", time.strftime("pen_%m%d_%H%M%S.png"))
        imwrite(path, img)
        log(f"已存畫面 {path}")
        return

    tab = imread(os.path.join(TPL, "tab_pen.png"))
    global TPL_NO, TPL_PANEL, TPL_TAB
    TPL_TAB = tab
    TPL_NO = imread(os.path.join(TPL, "btn_no.png"))
    TPL_PANEL = imread(os.path.join(TPL, "panel_time.png"))
    if not (args.once or args.dry_run):
        log(f"開始自動清便便:每 {INTERVAL} 秒檢查一次。按 q 停止。")
    try:
        while True:
            round_once(tab, dry=args.dry_run)
            if args.once or args.dry_run:
                break
            end = time.time() + INTERVAL
            while time.time() < end:
                if msvcrt.kbhit() and msvcrt.getwch().lower() == "q":
                    log("手動停止")
                    return
                time.sleep(0.2)
    except KeyboardInterrupt:
        log("手動停止")


if __name__ == "__main__":
    main()

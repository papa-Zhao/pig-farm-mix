r"""養豬場MIX 狩獵練習場 自動狩獵

用法:先在 BlueStacks 進入「狩獵練習場」(看得到「開始」按鈕或正在狩獵的畫面),再執行
    啟動.bat                     # 連續 50 頭後自動停止
或  python hunt.py --target 10   # 改成 10 頭
    python hunt.py --debug       # 每次丟繩都存截圖到 debug 資料夾,方便調整
執行中在這個視窗按 q 或 Ctrl+C 停止。

規則(實測):丟繩沒套到 → 連續數歸零;套到 → +1。每組 3 次,用完會跳「現在連續 N 頭」
(只是暫停,不會歸零)。每隻豬約 10 秒。所以這個腳本只在「豬停住 + 圈圈確實對準」時才放手。
"""
import argparse, glob, json, msvcrt, os, random, subprocess, threading, time
import cv2
import numpy as np
from adb_path import ADB

# ===== 設定 =====
DEVICE = "127.0.0.1:6610"
TOUCH_DEV = "/dev/input/event3"   # 啟動時會依名稱 "BlueStacks Virtual Touch" 自動找

# 按下時黃色圈圈固定出現在 RING_HOME,之後手指每移動 1px,圈圈移動 RING_GAIN px
PRESS_AT = (450, 1000)
RING_HOME = (450, 800)
RING_GAIN = 6.0
RING_LIMIT = (110, 565, 790, 1300)   # 圈圈中心能到的範圍
FIELD = (60, 540, 840, 1290)         # 豬活動區域 x0, y0, x1, y1
MIN_PIG_AREA = 6000
SINGLE_MAX_AREA = 21000   # 一隻豬大約 14000~16000;超過就是兩隻以上疊在一起
SINGLE_MAX_W = 240
SINGLE_MAX_H = 185

SETTLE = 0.0           # 放開時直接帶新位置,遊戲就用那個位置丟(實測),不用先等圈圈到位
FLIGHT = 0.44          # 放開到繩子落地的時間(實測)
# 遊戲真正判定「套到沒」是在放開後約 0.65 秒(MuMu 讀記憶體實測:落地 0.46 秒、判定 ~0.65、套到的豬 0.76 秒停住),
# 所以要瞄「0.65 秒後」豬的位置。判定範圍約 左右 ±80px、上下 ±35px。
JUDGE = 0.65
# 豬每 1.4 秒換一段直線(記憶體實測)。判定時刻要落在同一段裡:直走時間 + JUDGE + 0.15 秒餘裕 <= 1.4
SEGMENT = 1.4
MAX_VX = 200           # 好時機的豬橫向最快 px/秒(判定時間有 ~0.1 秒不確定,橫向範圍 ±80)
MAX_VY = 90            # 縱向最快 px/秒(縱向範圍只有 ±35,斜走/上下走的快豬最常失手)
MOVE_EVERY = 0.1       # 按住時多久更新一次圈圈位置(秒)
FIT_WINDOW = 0.4       # 用最近幾秒的位置估計豬的直線移動
LEAD_SCALE = 1.0       # 預測移動距離的倍數(<1 = 保守一點,豬常轉彎時有用)
AIM_DY = 10            # 圈圈瞄在豬中心往下幾 px。實測 1141 次:豬比瞄準點高 25px 以上就常失手、低 80px 還套得到 → 30 太低,改 10
PIG_AREA = (118, 695, 800, 1183)   # 實測豬中心只會在這個範圍內,碰到邊就會轉向
EDGE_MARGIN = 20       # 預測落點離 PIG_AREA 邊緣至少這麼遠才丟(碰邊轉彎另外由 edge_time 判斷)
EDGE_TOP = 30
# 豬每段直走固定 1.4 秒(記憶體實測)。判定在 0.65 秒後,所以這段已經直走 0.35~0.6 秒時丟:
# 夠久才估得準速度,又不會在判定前換段
MIN_STRAIGHT = 0.35
MAX_STRAIGHT = SEGMENT - JUDGE - 0.15
SEEN_TURN = 0.15       # 這段直走開始前至少還要看過這麼久(=親眼看到轉彎),否則不知道已經直走多久
GOOD_RESID = 4         # 好時機要走得更直(實測殘差<4 命中 98%,4~6 只有 88%)
MIN_SPEED = 50        # 停住的豬隨時會起步,不好預測
MIN_EDGE_TIME = 0.8    # 照目前速度這麼多秒內會碰到邊或大樹的不丟(碰邊前就會轉彎;實測加上這條模擬命中 77%→96%)
MAX_RESID = 6          # 豬最近 FIT_WINDOW 秒偏離直線的程度(px)低於這個才丟 = 走得很穩
MAX_SPEED = 330        # 豬太快(px/秒)就不丟(模擬:250~330 命中 99%,原本 250 白白少了很多好時機)
DEADLINE = 2.0
STRICT_UNTIL = 7.0     # 計時器剩這麼多秒以上時,只丟最有把握的時機(5.0 時被迫丟從 20% 增到 31%,不划算)
# 時間快到時,剩幾秒以上要求的最低命中機率(剩越多時間越挑剔)
LATE_NEED = [(1.4, 0.9), (0.9, 0.82), (-1.0, 0.7)]
LAST_CALL = 0.3        # 計時器剩這麼多秒還沒有好時機 → 不丟,按著等遊戲自動丟(自動丟不會讓連續數歸零)
UNKNOWN_LIMIT = 20     # 自動恢復都試過後,還連續幾秒認不得畫面就停止
RECOVER_AFTER = 8      # 認不得畫面幾秒後開始自動恢復

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(HERE, "templates")
DEBUG_DIR = os.path.join(HERE, "debug")
# 各種狀況(直走秒數|碰邊秒數|走或停)的命中機率,由 sim_forced.py 用觀察模式的資料算出
try:
    with open(os.path.join(HERE, "hit_table.json"), encoding="utf-8") as _f:
        HIT_TABLE = json.load(_f)
except (OSError, ValueError):
    HIT_TABLE = {}
STREAK_BOX = (slice(215, 280), slice(232, 318))
TIMER_BOX = (slice(215, 280), slice(712, 800))


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def imread(path, flags=cv2.IMREAD_COLOR):
    return cv2.imdecode(np.fromfile(path, np.uint8), flags)


def imwrite(path, img):
    cv2.imencode(".png", img)[1].tofile(path)


# ---------- 裝置 ----------
class WindowCapture:
    """直接從 BlueStacks 的畫面視窗截圖(PrintWindow),比 ADB 截圖快約 10 倍。"""

    def __init__(self):
        self.hwnd = None
        try:
            import ctypes, win32gui, win32ui
            ctypes.windll.user32.SetProcessDPIAware()
            self.ctypes, self.win32gui, self.win32ui = ctypes, win32gui, win32ui
            found = []
            win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.GetWindowText(h) == "BlueStacks Desktop" else None, None)
            for top in found:
                kids = []
                win32gui.EnumChildWindows(top, lambda c, _: kids.append(c), None)
                for c in kids:
                    if win32gui.GetClassName(c) == "BlueStacksApp":
                        self.hwnd = c
                        return
        except Exception:
            self.hwnd = None

    def grab(self):
        g, ui = self.win32gui, self.win32ui
        try:
            _, _, w, h = g.GetClientRect(self.hwnd)
            if w < 100 or h < 100:   # 視窗被縮到最小
                return None
            hdc = g.GetWindowDC(self.hwnd)
            mdc = ui.CreateDCFromHandle(hdc); sdc = mdc.CreateCompatibleDC()
            bmp = ui.CreateBitmap(); bmp.CreateCompatibleBitmap(mdc, w, h); sdc.SelectObject(bmp)
            self.ctypes.windll.user32.PrintWindow(self.hwnd, sdc.GetSafeHdc(), 3)
            a = np.frombuffer(bmp.GetBitmapBits(True), np.uint8).reshape(h, w, 4)
            g.DeleteObject(bmp.GetHandle()); sdc.DeleteDC(); mdc.DeleteDC(); g.ReleaseDC(self.hwnd, hdc)
            if a[..., :3].max() == 0:  # 全黑 = 截不到
                return None
            size = (1600, 900) if w > h else (900, 1600)   # 橫的 = BlueStacks 跳到桌面/視窗模式
            return cv2.resize(cv2.cvtColor(a, cv2.COLOR_BGRA2BGR), size, interpolation=cv2.INTER_LINEAR)
        except Exception:
            return None


def content_rect(img):
    """遊戲畫面四周的黑邊。正常全螢幕回傳 None,有黑邊回傳 (x, y, w, h)。
    (遊戲重開後 BlueStacks 有時會把遊戲縮小一點、上方留 48px、左右留 12~15px 黑邊)"""
    m = img.max(axis=2) > 20
    rows = np.where(m.mean(axis=1) > 0.3)[0]
    cols = np.where(m.mean(axis=0) > 0.3)[0]
    if len(rows) < 1000 or len(cols) < 500:
        return None   # 幾乎全黑(轉場中)就當沒變
    x0, x1, y0, y1 = int(cols[0]), int(cols[-1]) + 1, int(rows[0]), int(rows[-1]) + 1
    if x0 <= 2 and y0 <= 2 and x1 >= 898 and y1 >= 1598:
        return None
    w, h = x1 - x0, y1 - y0
    if not (0.53 < w / h < 0.6 and w > 700):   # 不是 9:16 的遊戲畫面,不理
        return None
    return (x0, y0, w, h)


def normalize(img, rect):
    if rect is None:
        return img
    x, y, w, h = rect
    return cv2.resize(img[y:y + h, x:x + w], (900, 1600), interpolation=cv2.INTER_LINEAR)


class Device:
    def __init__(self):
        global TOUCH_DEV
        subprocess.run([ADB, "connect", DEVICE], capture_output=True)
        out = subprocess.run([ADB, "-s", DEVICE, "shell", "getevent", "-p"], capture_output=True,
                             text=True, errors="ignore", timeout=10).stdout
        cur = None
        for line in out.splitlines():
            if line.startswith("add device"):
                cur = line.split(":", 1)[1].strip()
            elif "BlueStacks Virtual Touch" in line and cur:
                TOUCH_DEV = cur
                break
        self.shell = subprocess.Popen([ADB, "-s", DEVICE, "shell"], stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.frame, self.frame_t = None, 0.0
        self.raw, self.landscape, self.rect = None, False, None
        self.lock = threading.Lock()
        self.running = True
        threading.Thread(target=self._grab_loop, daemon=True).start()

    def _grab_loop(self):
        win = WindowCapture()
        if win.hwnd:
            log("使用 BlueStacks 視窗快速截圖(約 30 張/秒)。請不要把 BlueStacks 縮到最小。")
        else:
            log("找不到 BlueStacks 視窗,改用 ADB 截圖(較慢)")
        slow = False
        rect_t, rect_new = 0.0, None
        while self.running:
            t0 = time.time()
            img = win.grab() if win.hwnd else None
            if win.hwnd and (img is None) != slow:
                slow = img is None
                log("BlueStacks 視窗被縮小或擋住,改用較慢的 ADB 截圖,準度會下降" if slow
                    else "恢復快速截圖")
            if img is None:
                raw = subprocess.run([ADB, "-s", DEVICE, "exec-out", "screencap", "-p"],
                                     capture_output=True).stdout
                img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
            t1 = time.time()
            if img is not None:
                land = img.shape[1] > img.shape[0]
                if land:   # 桌面/視窗模式:畫面認不得,交給 recover() 用原始畫面處理
                    norm = np.zeros((1600, 900, 3), np.uint8)
                else:
                    if t0 - rect_t > 0.5:
                        r = content_rect(img)
                        if r != self.rect:
                            if r == rect_new:      # 連續兩次一樣才換,避免誤判
                                self.rect = r
                                log("遊戲畫面範圍改變:" + ("正常全螢幕" if r is None else f"有黑邊 {r}"))
                            rect_new = r
                        rect_t = t0
                    norm = normalize(img, self.rect)
                with self.lock:
                    self.frame, self.frame_t = norm, t0 + (t1 - t0) * 0.5
                    self.raw, self.landscape = img, land
            else:
                time.sleep(0.05)

    def latest(self, newer_than=0.0, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if self.frame is not None and self.frame_t > newer_than:
                    return self.frame, self.frame_t
            time.sleep(0.01)
        raise RuntimeError("抓不到 BlueStacks 畫面,請確認 BlueStacks 有開、ADB 有開啟")

    def fresh(self):
        return self.latest(newer_than=time.time() - 0.05)

    def send(self, cmd):
        self.shell.stdin.write((cmd + "\n").encode())
        self.shell.stdin.flush()

    def to_screen(self, x, y):
        """遊戲座標(900x1600,已去掉黑邊)→ 真正的螢幕座標。"""
        r = self.rect
        if r is None:
            return x, y
        rx, ry, rw, rh = r
        return rx + x * rw / 900, ry + y * rh / 1600

    def tap(self, x, y):
        x, y = self.to_screen(x + random.randint(-8, 8), y + random.randint(-6, 6))
        self.send(f"input tap {int(x)} {int(y)}")

    def tap_raw(self, x, y):
        """原始螢幕座標(桌面模式用,不換算)。"""
        self.send(f"input tap {int(x)} {int(y)}")

    def touch(self, action, x, y):
        x, y = self.to_screen(x, y)
        # 直接寫觸控事件到 BlueStacks 虛擬觸控裝置,比 input motionevent 快很多也不會塞車
        # 裝置座標是轉過的: 軸53 = 1 - y/1600, 軸54 = x/900 (範圍 0~32767)
        ev = lambda t, c, v: f"sendevent {TOUCH_DEV} {t} {c} {v}"
        pos = [ev(3, 53, int((1 - y / 1600) * 32767)), ev(3, 54, int(x / 900 * 32767))]
        if action == "DOWN":
            cmds = [ev(3, 47, 0), ev(3, 57, 7)] + pos + [ev(1, 330, 1), ev(0, 0, 0)]
        elif action == "MOVE":
            cmds = pos + [ev(0, 0, 0)]
        else:
            cmds = pos + [ev(0, 0, 0), ev(3, 57, -1), ev(1, 330, 0), ev(0, 0, 0)]
        self.send(" ; ".join(cmds))

    def release(self):
        ev = lambda t, c, v: f"sendevent {TOUCH_DEV} {t} {c} {v}"
        return " ; ".join([ev(3, 47, 0), ev(3, 57, -1), ev(1, 330, 0), ev(0, 0, 0)])

    def close(self):
        self.running = False
        try:
            # 中途停止時手指可能還按著,一定要放開,不然遊戲會卡住
            subprocess.run([ADB, "-s", DEVICE, "shell", self.release()], capture_output=True, timeout=5)
            self.shell.stdin.close(); self.shell.terminate()
        except Exception:
            pass


# ---------- 畫面辨識 ----------
class Vision:
    def __init__(self):
        self.t = {os.path.basename(f)[:-4]: imread(f) for f in glob.glob(os.path.join(TPL_DIR, "*.png"))}
        self.digits = {os.path.basename(f)[0]: imread(f, cv2.IMREAD_GRAYSCALE)
                       for f in glob.glob(os.path.join(TPL_DIR, "digits", "*.png"))}

    def find(self, img, name, thresh=0.85):
        tpl = self.t[name]
        res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score < thresh:
            return None
        h, w = tpl.shape[:2]
        return loc[0] + w // 2, loc[1] + h // 2

    def in_game(self, img):
        """右上角碼錶清楚可見、畫面沒有變暗 = 正在狩獵、沒有跳出視窗。"""
        roi = img[150:320, 480:680]
        if self.find(roi, "stopwatch", 0.9) is None:
            return False
        # 跳出視窗時畫面會變暗(實測:正常約 197,變暗約 132);樣板比對本身不在乎明暗
        return roi.mean() > 165

    def _read_number(self, region):
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        g, r = region[..., 1].astype(int), region[..., 2].astype(int)
        # 150:有黑邊時畫面會縮放,數字筆畫變淡,130 會把「5」切成兩半
        m = ((hsv[..., 2] < 150) | ((r > 170) & (g < 110))).astype(np.uint8) * 255
        n, _, st, _ = cv2.connectedComponentsWithStats(m)
        glyphs = []
        for i in range(1, n):
            x, y, w, h, a = st[i]
            if h >= 25 and a >= 60:
                glyphs.append((x, cv2.resize(m[y:y + h, x:x + w], (24, 36), interpolation=cv2.INTER_AREA)))
        s = ""
        for _, gl in sorted(glyphs, key=lambda t: t[0]):
            s += max(self.digits, key=lambda d: cv2.matchTemplate(gl, self.digits[d], cv2.TM_CCOEFF_NORMED)[0][0])
        return s

    def streak(self, img):
        s = self._read_number(img[STREAK_BOX])
        return int(s) if s else None

    def timer(self, img):
        s = self._read_number(img[TIMER_BOX])  # 例如 "68" = 6.8 秒
        return int(s) / 10 if s else None


def find_pigs(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = (hsv[..., i].astype(np.int16) for i in range(3))
    m = ((V > 150) & ((S < 70) | (H < 22) | (H > 160))).astype(np.uint8) * 255
    x0, y0, x1, y1 = FIELD
    mask = np.zeros_like(m)
    mask[y0:y1, x0:x1] = m[y0:y1, x0:x1]
    mask[1270:, 510:] = 0  # 右下角「還有 N 次」
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    n, _, stats, cent = cv2.connectedComponentsWithStats(mask)
    return [cent[i] for i in range(1, n) if stats[i][4] >= MIN_PIG_AREA]


def find_single_pigs(img):
    """只回傳「單獨一隻」的豬(和別隻疊在一起的不要,因為中心點會落在兩隻中間)。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = (hsv[..., i].astype(np.int16) for i in range(3))
    m = ((V > 150) & ((S < 70) | (H < 22) | (H > 160))).astype(np.uint8) * 255
    x0, y0, x1, y1 = FIELD
    mask = np.zeros_like(m)
    mask[y0:y1, x0:x1] = m[y0:y1, x0:x1]
    mask[1270:, 510:] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    n, _, stats, cent = cv2.connectedComponentsWithStats(mask)
    singles, allp = [], []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a < MIN_PIG_AREA:
            continue
        allp.append(cent[i])
        if a <= SINGLE_MAX_AREA and w <= SINGLE_MAX_W and h <= SINGLE_MAX_H:
            singles.append(cent[i])
    return singles, allp


def find_ring(img):
    m = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (25, 200, 220), (35, 255, 255))
    m[:500] = 0
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return None
    i = 1 + int(np.argmax(st[1:, 4]))
    x, y, w, h, a = st[i]
    if a < 400:
        return None
    return np.array([x + w / 2, y + h / 2])


def ring_to_finger(target):
    lx0, ly0, lx1, ly1 = RING_LIMIT
    rx, ry = np.clip(target[0], lx0, lx1), np.clip(target[1] + AIM_DY, ly0, ly1)
    return (PRESS_AT[0] + (rx - RING_HOME[0]) / RING_GAIN,
            PRESS_AT[1] + (ry - RING_HOME[1]) / RING_GAIN)


def reachable(p):
    lx0, ly0, lx1, ly1 = RING_LIMIT
    return lx0 + 10 <= p[0] <= lx1 - 10 and ly0 + 10 <= p[1] <= ly1 - 10


# ---------- 丟繩 ----------
def fit_track(hist):
    """用最近幾點做直線擬合,回傳 (速度向量, 擬合誤差 px, 時間原點, 原點位置)。"""
    ts = np.array([h[0] for h in hist]); ps = np.array([h[1] for h in hist])
    t0 = ts[-1]
    A = np.stack([ts - t0, np.ones_like(ts)], 1)
    coef, *_ = np.linalg.lstsq(A, ps, rcond=None)   # coef[0]=速度, coef[1]=t0 時的位置
    resid = np.sqrt(np.mean(np.sum((A @ coef - ps) ** 2, 1)))
    return coef[0], resid, t0, coef[1]


def predict(hist, when):
    """預測 hist 這隻豬在 when 時的位置(用最近 FIT_WINDOW 秒擬合直線,乘上 LEAD_SCALE)。"""
    vel, resid, t0, p0 = fit_track(hist)
    return p0 + vel * (when - t0) * LEAD_SCALE, vel, resid


def straight_age(long_hist, tol=MAX_RESID):
    """這隻豬已經沿同一直線(或停住)走了多久(秒)。"""
    if len(long_hist) < 4:
        return 0.0
    best = long_hist[-1][0] - long_hist[-4][0]
    for i in range(len(long_hist) - 4, -1, -1):
        if fit_track(long_hist[i:])[1] > tol:
            break
        best = long_hist[-1][0] - long_hist[i][0]
    return float(best)


class Trees(list):
    """樹的外框清單,另外帶著樹葉的遮罩(.mask,座標從 y=540 起),判斷繩圈會不會落在樹上用。"""
    mask = None


def find_trees(img):
    """場上的大樹(連續 11 頭起左邊一棵、21 頭起右邊再一棵)。豬會走到樹後面被擋住,繩子丟到樹上套不到。
    樹葉的色相(約 44)比草地(約 35)偏綠,用色相分辨;舊版只抓深綠色,淺綠的前排樹葉抓不到。
    2027-01-02:期間限定狩獵場的草地色相 41、飽和度 75~87(樹葉 118 以上)→ 飽和度門檻 70 → 100;
    以前整片草地都當成樹葉,沒有一處是安全的,最後不管樹直接丟,35 繩落空 9 繩。"""
    hsv = cv2.cvtColor(img[540:1290], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (39, 100, 40), (85, 255, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    keep = [i for i in range(1, n) if st[i][4] > 6000]
    out = Trees((st[i][0], st[i][1] + 540, st[i][2], st[i][3]) for i in keep)
    # 樹幹(粗的深棕色;豬的輪廓線很細,開運算會去掉)。繩圈碰到樹幹也套不到(MuMu 實測)
    trunk = cv2.inRange(hsv, (0, 90, 50), (25, 255, 150))
    trunk = cv2.morphologyEx(trunk, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8)) > 0
    trunk[1250 - 540:] = False      # 最下面是繩子(也是棕色)
    m = np.isin(lab, keep) | trunk if keep else trunk
    out.mask = m if m.any() else None
    return out


def fit_window_for(age, seen_turn):
    """預測要用多長的資料:剛轉彎(直走 < 0.45 秒)只用最近 0.2 秒,才不會把轉彎前的動作算進去(模擬 57%→85%)。"""
    return 0.2 if seen_turn and age < 0.45 else FIT_WINDOW


def table_key(age, seen_turn, edge, speed):
    if not seen_turn:
        a = "未見轉彎"
    else:
        a = next((n for lim, n in ((0.2, "0~.2"), (0.45, ".2~.45"), (0.8, ".45~.8"), (1.2, ".8~1.2")) if age < lim), ">1.2")
    e = "<.5" if edge < 0.5 else ".5~.8" if edge < 0.8 else ">.8"
    return f"{a}|{e}|{'停' if speed < MIN_SPEED else '走'}"


def hit_chance(tr):
    """依觀察模式模擬出的表(hit_table.json),估計現在丟這隻豬的命中機率。"""
    p = HIT_TABLE.get(table_key(tr["age"], tr["seen_turn"], tr["edge"], tr["speed"]), 0.3)
    if not tr["ok_spot"]:
        p *= 0.6
    if not tr["single"]:
        p *= 0.7
    if tr["speed"] >= MAX_SPEED or tr["resid"] > MAX_RESID * 2:
        p *= 0.7
    return p


# 每種狀況下「豬落地時真正位置 - 預測位置」的經驗分布(沿走向座標),由 sim_multi.py 從觀察資料算出
try:
    with open(os.path.join(HERE, "clouds.json"), encoding="utf-8") as _f:
        CLOUDS = {k: np.array(v) for k, v in json.load(_f).items()}
except (OSError, ValueError):
    CLOUDS = {}
ZONE_X, ZONE_Y0, ZONE_Y1 = 75, -40, 50   # 豬 - 瞄準點 在這範圍內算套到(實測)


def cloud_key(tr):
    if not tr["seen_turn"]:
        a = "u"
    else:
        a = next((n for lim, n in ((0.2, "a0"), (0.45, "a1"), (0.8, "a2"), (1.2, "a3")) if tr["age"] < lim), "a4")
    e = "e0" if tr["edge"] < 0.5 else "e1" if tr["edge"] < 0.8 else "e2"
    m = "still" if tr["speed"] < MIN_SPEED else ("fast" if tr["speed"] >= 200 else "walk")
    return f"{a}|{e}|{m}"


def p_catch(tr, aim_pt):
    """這隻豬落地時在繩圈範圍內的機率(經驗分布)。"""
    c = CLOUDS.get(cloud_key(tr))
    if c is None or len(c) < 15:
        return 0.0
    v = tr["vel"]; n = float(np.linalg.norm(v))
    if n < MIN_SPEED:
        u, w = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    else:
        u = v / n; w = np.array([-u[1], u[0]])
    pts = tr["aim"] + np.outer(c[:, 0], u) + np.outer(c[:, 1], w)
    d = pts - aim_pt
    return float(np.mean((np.abs(d[:, 0]) < ZONE_X) & (d[:, 1] > ZONE_Y0) & (d[:, 1] < ZONE_Y1)))


def multi_aim(tracks):
    """被迫丟時:找「任何一隻豬落在繩圈裡」機率最高的瞄準點(可以瞄在幾隻豬之間)。
    觀察資料交叉驗證:預估 70~85% 的情況 78→82%,< 70% 的情況 42→56%。"""
    cands = []
    for tr in tracks:
        for k in (0.0, 0.5, 0.75, 1.0, 1.15):
            cands.append(tr["c"] + (tr["aim"] - tr["c"]) * k)
    for a in tracks:
        for b in tracks:
            if a is not b and np.linalg.norm(a["aim"] - b["aim"]) < 160:
                cands.append((a["aim"] + b["aim"]) / 2)
    best = (-1.0, None)
    for c in cands:
        if not reachable(c):
            continue
        miss = 1.0
        for tr in tracks:
            miss *= 1 - p_catch(tr, c)
        if 1 - miss > best[0]:
            best = (1 - miss, c)
    return best


def edge_time(p, vel, trees):
    """照目前速度,這隻豬幾秒後會碰到 PIG_AREA 邊緣或大樹(豬碰邊前就會轉彎)。"""
    best = 9.0
    for ax in (0, 1):
        v = vel[ax]
        lo, hi = PIG_AREA[ax], PIG_AREA[ax + 2]
        if v > 1:
            best = min(best, (hi - p[ax]) / v)
        elif v < -1:
            best = min(best, (lo - p[ax]) / v)
    m = getattr(trees, "mask", None)
    if m is not None:          # 沿目前方向走,幾秒後走到樹後面(被樹葉擋住)
        for s in np.arange(0.05, min(best, 1.5), 0.05):
            if leaf_near(p + vel * s, m, 50, 20):
                best = min(best, s)
                break
    return float(best)


def leaf_near(p, m, rx, ry):
    x, y = int(p[0]), int(p[1]) - 540
    y0, y1, x0, x1 = max(y - ry, 0), max(y + ry, 0), max(x - rx, 0), max(x + rx, 0)
    return m[y0:y1, x0:x1].any()


def near_tree(p, trees, rx=150, ry=70):
    """整個繩圈(約寬 240、高 90)加一點餘裕的範圍內有樹葉或樹幹 = 不丟
    (MuMu 實測:繩圈邊緣碰到樹葉/樹幹就套不到)。"""
    m = getattr(trees, "mask", None)
    return m is not None and leaf_near(p, m, rx, ry)


def strict_ok(tr, left):
    """好時機再依剩餘秒數加嚴(實測:慢豬 <70 只有 90%、碰邊 <1 秒 86%、右側/下方邊緣 ~88%、直走 >=0.8 秒 57%)。"""
    a = tr["aim"]
    if tr["age"] > MAX_STRAIGHT:
        return False
    if left > STRICT_UNTIL:
        return (tr["speed"] >= 70 and tr["edge"] >= 1.5 and a[0] < 700 and a[1] < 1100)
    return True


def aim(dev, vis, debug, n_throw):
    """按住 → 追一隻單獨的豬 → 等它走得穩 → 圈圈對準預測落點 → 放開。回傳本次資訊或 None。"""
    img, t = dev.latest()
    if not vis.in_game(img) or not find_pigs(img):
        return None
    # 按下後確認圈圈真的出現了(剛丟完的冷卻時間內遊戲會忽略觸控),沒有就放開重按
    for _ in range(6):
        dev.touch("DOWN", *PRESS_AT)
        t_down = time.time()
        ring = None
        while time.time() - t_down < 0.35 and ring is None:
            img, t = dev.latest(newer_than=t)
            if not vis.in_game(img):
                dev.touch("UP", *PRESS_AT)
                return None
            ring = find_ring(img)
        if ring is not None:
            break
        dev.touch("UP", *PRESS_AT)
        time.sleep(0.25)
    else:
        return None
    finger, aim_at = PRESS_AT, np.array(RING_HOME, float)
    # 同時追蹤畫面上每一隻單獨的豬,哪一隻先進入「好時機」就丟哪一隻
    tracks = []               # 每隻: {"long": 最近 2.5 秒 [(時間, 位置)], "seen": 最後看到的時間}
    focus = None              # 目前圈圈跟著的那隻
    blockers = {}
    t_start, t_move, reason = time.time(), 0.0, ""
    while True:
        img, t = dev.latest(newer_than=t)
        if not vis.in_game(img):  # 跳出視窗了:放開手指,不算一次
            dev.touch("UP", *PRESS_AT)
            return None
        singles, pigs = find_single_pigs(img)
        # 追蹤所有豬團(包括幾隻疊在一起的);平常只對單獨的豬丟,時間快到才考慮豬團
        # 把這一格的豬配對到既有的軌跡(用預測位置,距離 < 60)
        free = list(range(len(pigs)))
        for tr in tracks:
            h = tr["long"]
            short = [x for x in h if t - x[0] <= FIT_WINDOW]
            guess = predict(short, t)[0] if len(short) >= 3 else h[-1][1]
            cand = [(np.linalg.norm(pigs[i] - guess), i) for i in free]
            if cand and min(cand)[0] < 60:
                i = min(cand)[1]
                free.remove(i)
                tr["long"] = [x for x in h if t - x[0] <= 2.5] + [(t, pigs[i])]
                tr["seen"] = t
        tracks = [tr for tr in tracks if t - tr["seen"] < 0.12]
        for i in free:
            tracks.append({"long": [(t, pigs[i])], "seen": t})
        if focus is not None and not any(focus is tr for tr in tracks):
            focus = None

        # 算每一隻的狀態
        trees = find_trees(img)
        ax0, ay0, ax1, ay1 = PIG_AREA
        land_t = time.time() + SETTLE + JUDGE   # 瞄「判定那一刻」的位置
        for tr in tracks:
            h = tr["long"]
            short = [x for x in h if t - x[0] <= FIT_WINDOW]
            tr["c"] = h[-1][1]
            tr["single"] = tr["seen"] == t and any(np.linalg.norm(tr["c"] - s) < 1 for s in singles)
            tr["span"] = short[-1][0] - short[0][0]
            if len(short) >= 3:
                tr["aim"], vel, tr["resid"] = predict(short, land_t)
                tr["vel"], tr["speed"] = vel, float(np.linalg.norm(vel))
            else:
                tr["aim"], tr["vel"], tr["resid"], tr["speed"] = h[-1][1], np.zeros(2), 99.0, 0.0
            tr["age"] = straight_age(h) if len(h) >= 4 else 0.0
            tr["seen_turn"] = tr["age"] <= h[-1][0] - h[0][0] - SEEN_TURN
            tr["win"] = fit_window_for(tr["age"], tr["seen_turn"])
            aim_hist = [x for x in h if t - x[0] <= tr["win"]]
            if tr["win"] < FIT_WINDOW and len(aim_hist) >= 3:
                tr["aim"] = predict(aim_hist, land_t)[0]
            a = tr["aim"]
            tr["ok_spot"] = (reachable(a) and not near_tree(a, trees)
                             and ax0 + EDGE_MARGIN < a[0] < ax1 - EDGE_MARGIN
                             and ay0 + EDGE_TOP < a[1] < ay1 - EDGE_MARGIN)
            tr["steady"] = (tr["span"] >= FIT_WINDOW * 0.8 and tr["resid"] < MAX_RESID
                            and MIN_SPEED <= tr["speed"] < MAX_SPEED)
            tr["edge"] = edge_time(tr["c"], tr["vel"], trees) if tr["speed"] > 0 else 9.0
            tr["good"] = (tr["single"] and tr["steady"] and tr["resid"] < GOOD_RESID and tr["ok_spot"] and tr["seen_turn"]
                          and MIN_STRAIGHT <= tr["age"] <= MAX_STRAIGHT and tr["edge"] >= MIN_EDGE_TIME
                          and abs(tr["vel"][0]) <= MAX_VX and abs(tr["vel"][1]) <= MAX_VY)
            tr["p"] = hit_chance(tr)
        if not tracks:
            continue
        # 記錄:最接近好時機的那隻是卡在哪個條件(調參數用)
        conds = lambda tr: {"單獨": tr["single"], "穩": tr["steady"], "直": tr["resid"] < GOOD_RESID,
                            "位置": tr["ok_spot"], "看到轉彎": tr["seen_turn"],
                            "直走窗": MIN_STRAIGHT <= tr["age"] <= MAX_STRAIGHT, "碰邊": tr["edge"] >= MIN_EDGE_TIME,
                            "速度": abs(tr["vel"][0]) <= MAX_VX and abs(tr["vel"][1]) <= MAX_VY}
        cl = max((conds(tr) for tr in tracks), key=lambda d: sum(d.values()))
        for k, v in cl.items():
            if not v:
                blockers[k] = blockers.get(k, 0) + 1
        blockers["_frames"] = blockers.get("_frames", 0) + 1

        # 圈圈跟著「最快會進入好時機」的那隻:走得穩、剛轉彎不久的優先
        def promise(tr):
            s = 0.0
            if tr["good"]:
                s += 100
            if tr["steady"] and tr["seen_turn"] and tr["age"] < MIN_STRAIGHT:
                s += 50 - 40 * tr["age"]
            if tr["ok_spot"]:
                s += 20
            if tr["single"]:
                s += 30
            return s - 0.05 * abs(tr["c"][0] - 450)
        best = max(tracks, key=promise)
        if focus is None or promise(best) > promise(focus) + 15:
            focus = best

        now = time.time()
        if now - t_move >= MOVE_EVERY:
            aim_at = focus["aim"]
            finger = ring_to_finger(aim_at)
            dev.touch("MOVE", *finger)
            t_move = now

        timer = vis.timer(img)
        goods = [tr for tr in tracks if tr["good"]]
        if not goods:   # 模擬命中 >= 95% 的狀況(例如碰邊 0.5~0.8 秒)也算好時機
            goods = [tr for tr in tracks if tr["p"] >= 0.95 and tr["single"] and tr["steady"]
                     and tr["resid"] < GOOD_RESID and tr["ok_spot"]
                     and abs(tr["vel"][0]) <= MAX_VX and abs(tr["vel"][1]) <= MAX_VY]
        # 10 秒冷靜思考:時間還多時只丟最有把握的(實測 430 次:嚴格條件 98%,其餘 86%),時間越少越放寬
        left = timer if timer is not None else 10.0 - (time.time() - t_start)
        goods = [tr for tr in goods if strict_ok(tr, left)]
        if goods:
            focus = max(goods, key=lambda tr: -abs(tr["age"] - 0.55))
            reason = "動作穩定"
            break
        # 時間快到也不硬丟(MuMu 實測:計時器歸零遊戲自動丟、或 3 次用完,都「不會」讓連續數歸零;
        # 硬丟沒把握的反而會歸零)。按著不動等遊戲自動丟,丟出後(冷卻中觸控會被忽略)再放開。
        if (timer is not None and timer <= LAST_CALL and time.time() - t_start > 0.5) or time.time() - t_start > 10.5:
            log(f"沒有好時機,讓時間跑完(剩 {timer} 秒),不硬丟")
            end, gone = time.time() + 2.5, 0
            while time.time() < end:
                img, t = dev.latest(newer_than=t)
                if not vis.in_game(img):
                    break
                gone = gone + 1 if find_ring(img) is None else 0
                if gone >= 3:        # 連續 3 格看不到圈圈 = 遊戲已自動丟出(避免偵測閃一下就提早放開)
                    break
            time.sleep(0.15)
            dev.touch("UP", *finger)
            time.sleep(0.5)
            return None

    # 被迫丟、而且沒什麼把握時:改瞄「任何一隻豬最可能經過」的點(可能在幾隻豬之間)
    override = None
    if reason != "動作穩定" and focus["p"] < 0.85 and CLOUDS:
        pm, pt = multi_aim(tracks)
        if pt is not None and pm > p_catch(focus, focus["aim"]) + 0.03:
            override = pt
            reason += f" 改瞄多隻({pm:.0%})"
            # 時間差:pt 是這一格算的落點,放開前再往後推一點點
            dt = time.time() - t
            if dt > 0.02:
                near = min(tracks, key=lambda tr: np.linalg.norm(tr["aim"] - pt))
                override = pt + near["vel"] * dt * 0.5

    h = focus["long"]
    hist = [x for x in h if t - x[0] <= focus.get("win", FIT_WINDOW)]
    if len(hist) < 3:
        hist = [x for x in h if t - x[0] <= FIT_WINDOW]
    long_hist = h
    c = h[-1][1]
    span, resid, speed, vel = focus["span"], focus["resid"], focus["speed"], focus["vel"]

    # 用最新資料重新對準,等圈圈到位(約 0.08 秒)再放開
    land_t = time.time() + SETTLE + JUDGE   # 瞄「判定那一刻」的位置
    if len(hist) >= 3:
        aim_at, vel, resid = predict(hist, land_t)
    else:
        aim_at = np.array(c if c is not None else RING_HOME, float)
    if override is not None:
        aim_at = np.array(override, float)
    # 豬不會跑出 PIG_AREA(碰邊會轉向),預測超出就拉回範圍內
    ax0, ay0, ax1, ay1 = PIG_AREA
    aim_at = np.array([np.clip(aim_at[0], ax0 + EDGE_MARGIN, ax1 - EDGE_MARGIN),
                       np.clip(aim_at[1], ay0 + EDGE_MARGIN, ay1 - EDGE_MARGIN)])
    finger = ring_to_finger(aim_at)
    dev.touch("MOVE", *finger)
    # 放開事件本身帶有位置,遊戲會直接丟到那裡(不用先等圈圈移過去)
    time.sleep(SETTLE)
    dev.touch("UP", *finger)
    t_up = time.time()
    rec = dict(reason=reason, speed=speed, resid=float(resid), span=span, hold=t_up - t_start,
               straight=straight_age(long_hist),
               p0=[float(v) for v in hist[-1][1]], age=float(t_up - hist[-1][0]),
               vel=[float(v) for v in vel], aim=[float(v) for v in aim_at], actual=None,
               edge=focus["edge"], streak=vis.streak(img), blockers=blockers)
    log(f"丟繩:{reason}  速度 {int(speed)} 誤差 {resid:.1f}  按住 {rec['hold']:.1f} 秒")

    # 落地前繼續追這隻豬,記下落地那一刻它真正在哪裡(調參數用)
    t_land = t_up + FLIGHT - 0.02
    tt = t
    rec["path"] = []   # 放開後 0.9 秒內這隻豬的位置(找出遊戲到底在哪一刻判定套到)
    while time.time() < t_up + (0.9 if debug else FLIGHT + 0.03):
        img, tt = dev.latest(newer_than=tt)
        pigs, _ = find_single_pigs(img)
        allp = find_pigs(img)
        cand = pigs or allp
        if cand:
            g = predict(hist, tt)[0]
            c = min(cand, key=lambda q: np.linalg.norm(q - g))
            if np.linalg.norm(c - g) < 150:
                hist.append((tt, c))
                rec["path"].append([round(tt - t_up, 3), float(c[0]), float(c[1])])
                if tt >= t_land - 0.03 and rec["actual"] is None:
                    rec["actual"] = [float(v) for v in c]
                    if debug:
                        imwrite(os.path.join(DEBUG_DIR, f"throw{n_throw:03d}_land0.png"), img)

    # 等結果:連續數變了、或跳出視窗,最多 2.5 秒
    before = rec["streak"] if rec["streak"] is not None else vis.streak(img)
    end = time.time() + 2.5
    while time.time() < end:
        img, _ = dev.fresh()
        if not vis.in_game(img) or vis.streak(img) != before:
            break
    # 套到了:等「狩獵成功」視窗出來,不要再對被套住的豬丟
    if vis.in_game(img) and (vis.streak(img) or 0) > (before or 0):
        end = time.time() + 4
        while time.time() < end and vis.in_game(img):
            img, _ = dev.fresh()
    time.sleep(0.3)
    return rec


# ---------- 主程式 ----------
def go_practice(dev, vis):
    """巡場結束後(停在養殖中心分頁):養殖中心 → 進貨小豬 → 小豬狩獵 → 狩獵練習場。
    「好」(進場說明)和「開始」交給主迴圈處理。每一步都先認畫面,認不得就不亂點。"""
    def wait_for(name, secs=4.0):
        end = time.time() + secs
        while time.time() < end:
            img, _ = dev.fresh()
            pos = vis.find(img, name, 0.85)
            if pos:
                return pos
            time.sleep(0.3)
        return None

    for attempt in range(3):
        # 先看現在在哪一步(巡場可能停在不同畫面,例如已經在小豬狩獵地圖)
        img, _ = dev.fresh()
        pos = vis.find(img, "nav_practice", 0.85)
        if pos:
            dev.tap(*pos); time.sleep(2.0)         # 狩獵練習場 → 跳出說明視窗,主迴圈會按「好」
            return True
        pos = vis.find(img, "nav_hunt", 0.85)
        if not pos:
            dev.tap(110, 205); time.sleep(1.5)    # 養殖中心分頁
            dev.tap(450, 365); time.sleep(1.5)    # 進貨小豬(已開著時點到的是標題,沒影響)
            pos = wait_for("nav_hunt")
            if not pos:
                continue
        dev.tap(*pos); time.sleep(2.0)             # 小豬狩獵
        pos = wait_for("nav_practice")
        if not pos:
            continue
        dev.tap(*pos); time.sleep(2.0)
        return True
    return False


def find_scaled(img, tpl, scales, thresh):
    """不同大小的同一個按鈕(標題畫面的「開始」和練習場的大小不同)。"""
    best = None
    for s in scales:
        t = cv2.resize(tpl, None, fx=s, fy=s)
        if t.shape[0] >= img.shape[0] or t.shape[1] >= img.shape[1]:
            continue
        r = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
        _, sc, _, loc = cv2.minMaxLoc(r)
        if sc >= thresh and (best is None or sc > best[0]):
            best = (sc, loc[0] + t.shape[1] // 2, loc[1] + t.shape[0] // 2)
    return best


def recover(dev, vis):
    """畫面認不得時試著自己恢復:
    1. BlueStacks 跳到桌面/視窗模式(畫面變橫的)→ 點視窗標題列的「視窗模式」鈕 → 全螢幕
    2. 遊戲被重開、停在標題畫面 → 點「開始」→ 走回狩獵練習場
    3. 停在遊戲其他畫面 → 直接走回狩獵練習場
    回傳 True = 做了某個動作(之後再看畫面)。"""
    with dev.lock:
        raw, land = dev.raw, dev.landscape
    if raw is None:
        return False
    if land:
        pos = vis.find(raw, "win_caption", 0.85)
        if pos is None:   # 視窗可能被縮小或在背景:點工作列上的遊戲圖示太冒險,交給使用者
            log("BlueStacks 在桌面模式,但找不到遊戲視窗的標題列")
            return False
        log("BlueStacks 跳到視窗模式,切回全螢幕")
        dev.tap_raw(*pos); time.sleep(1.5)
        with dev.lock:
            raw = dev.raw
        pos = vis.find(raw, "win_full", 0.95)
        if pos is None:
            log("找不到「全螢幕」選項")
            return False
        dev.tap_raw(*pos); time.sleep(4)
        return True
    img, _ = dev.fresh()
    st = find_scaled(img, vis.t["btn_start"], (0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.25, 1.4), 0.75)
    if st:
        log(f"看到「開始」(標題畫面?),點下去(相似度 {st[0]:.2f})")
        dev.tap(st[1], st[2]); time.sleep(8)
        # 開場可能有公告/登入獎勵視窗,按掉 OK/好
        for _ in range(5):
            img, _ = dev.fresh()
            pos = vis.find(img, "btn_ok") or vis.find(img, "btn_yes")
            if not pos:
                break
            dev.tap(*pos); time.sleep(2)
    log("試著走回狩獵練習場")
    return go_practice(dev, vis)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=50, help="連續成功幾頭後停止")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--watch", type=float, default=0, help="觀察模式:不丟繩,記錄豬的動作幾秒(存到 debug\\watch.pkl)")
    args = ap.parse_args()
    watch_rec, watch_t0 = [], time.time()
    if args.watch:
        args.debug = True
    if args.debug:
        os.makedirs(DEBUG_DIR, exist_ok=True)

    vis = Vision()
    # busy.lock 是每小時 AI 巡場在用遊戲的記號:它存在時暫停狩獵、不碰畫面,刪掉後自己走回狩獵練習場
    lock = os.path.join(HERE, "busy.lock")
    dev = Device()
    throws, hits, best, last_streak = 0, 0, 0, None
    unknown_since = None
    recover_tries = 0
    paused = False
    log(f"開始自動狩獵,目標連續 {args.target} 頭。按 q 停止。")
    try:
        while True:
            if msvcrt.kbhit() and msvcrt.getwch().lower() == "q":
                log("手動停止"); break
            if os.path.exists(lock):
                if not paused:
                    log("每小時巡場開始,狩獵暫停(巡場會離開練習場,連續數會重來)")
                    paused = True
                last_streak, unknown_since = None, None
                time.sleep(2); continue
            if paused:
                paused = False
                log("巡場結束,走回狩獵練習場")
                if not go_practice(dev, vis):
                    log("走不回狩獵練習場,交給自動恢復")
                continue
            img, _ = dev.fresh()

            streak = vis.streak(img)
            if streak is not None and streak != last_streak:
                if last_streak is not None:
                    if streak > last_streak:
                        log(f"套到了!連續 {streak} 頭")
                    else:
                        log(f"沒套到,連續數歸零(剛才連續 {last_streak} 頭)")
                last_streak = streak
                best = max(best, streak)
                if streak >= args.target:
                    log(f"已達成連續 {args.target} 頭!停止。請到遊戲裡確認獎勵。")
                    break

            # 「要繼續練習嗎?」視窗(套到後、或這組 3 次用完)→ 按「好」
            if vis.find(img, "continue_q", 0.8):
                time.sleep(0.6)  # 等視窗動畫跑完
                img, _ = dev.fresh()
                yes = vis.find(img, "btn_yes")
                if vis.find(img, "continue_q", 0.8) and yes:
                    if vis.find(img, "fail", 0.8):
                        log("這組 3 次用完,繼續下一組")
                    time.sleep(random.uniform(0.2, 0.6)); dev.tap(*yes); time.sleep(1.5)
                unknown_since = None; continue

            # 進場時的說明視窗、開始按鈕
            pos = None
            for name in ("btn_start", "btn_ok", "btn_yes"):
                pos = vis.find(img, name)
                if pos:
                    log(f"點擊 {name}")
                    time.sleep(random.uniform(0.3, 0.8)); dev.tap(*pos); time.sleep(1.5)
                    break
            if pos:
                unknown_since = None; continue

            if vis.in_game(img) and args.watch:
                # 觀察模式:不丟繩,只記錄豬的位置(分析豬怎麼走用)
                unknown_since = None
                t, t_end = 0.0, time.time() + 5.0
                while time.time() < t_end and (len(watch_rec) % 30 or vis.in_game(img)):
                    # 全速記錄,每 30 張檢查一次是否還在遊戲中
                    img, t = dev.latest(newer_than=t)
                    s, a = find_single_pigs(img)
                    watch_rec.append((t, [tuple(map(float, x)) for x in s], [tuple(map(float, x)) for x in a],
                                      list(find_trees(img))))
                if not vis.in_game(img):
                    watch_rec.append((t + 0.001, [], [], []))
                if time.time() - watch_t0 > args.watch:
                    log("觀察結束"); break
                continue

            if vis.in_game(img):
                unknown_since, recover_tries = None, 0
                before = vis.streak(img)
                info = aim(dev, vis, args.debug, throws + 1)
                if info is None:
                    time.sleep(0.1); continue
                throws += 1
                img2, _ = dev.fresh()
                after = vis.streak(img2)
                info["hit"] = after is not None and before is not None and after > before
                hits += info["hit"]
                log(f"命中率 {hits}/{throws} = {hits / throws:.0%}")
                if args.debug:  # 記錄每次丟繩的條件和結果,方便調參數
                    with open(os.path.join(DEBUG_DIR, "throws.jsonl"), "a", encoding="utf-8") as f:
                        f.write(json.dumps(info, ensure_ascii=False) + "\n")
                continue

            if unknown_since is None:
                unknown_since = time.time()
            elif time.time() - unknown_since > RECOVER_AFTER and recover_tries < 4:
                # 自動恢復(視窗模式 → 全螢幕、標題畫面 → 開始 → 走回練習場)
                recover_tries += 1
                log(f"認不得畫面 {RECOVER_AFTER} 秒,試著自動恢復(第 {recover_tries} 次)")
                recover(dev, vis)
                unknown_since = time.time()
                last_streak = None
                continue
            elif time.time() - unknown_since > UNKNOWN_LIMIT:
                path = os.path.join(HERE, "unknown_screen.png")
                with dev.lock:
                    raw = dev.raw
                imwrite(path, raw if raw is not None else img)
                log(f"認不得目前的畫面,自動恢復也沒用,已停止。截圖存在 {path}")
                break
            time.sleep(0.3)
    except KeyboardInterrupt:
        log("手動停止")
    finally:
        dev.close()
        if watch_rec:
            import pickle
            with open(os.path.join(DEBUG_DIR, "watch.pkl"), "wb") as f:
                pickle.dump(watch_rec, f)
        log(f"結束:最高連續 {best} 頭,共丟繩 {throws} 次")


if __name__ == "__main__":
    main()

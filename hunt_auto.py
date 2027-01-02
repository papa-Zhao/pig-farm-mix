r"""小豬狩獵自動化(真實狩獵場,用券):依 hunt_plan.py 的計畫選顏色瞄準、讀「狩獵成功」畫面決定 留(進貨)/ 放生重抓。

用法(在養豬場資料夾):
    python hunt_auto.py blue 草原 普通            # BLUE 用 1 張 NORMAL 券
    python hunt_auto.py money 山林 稀有           # 賺錢號(自動設 MUMU_DEV=127.0.0.1:16416)
    python hunt_auto.py blue 草原 普通 --dry      # 只走到選券畫面前、讀券數和小屋頭數,不用券
    python hunt_auto.py blue 歐洲 稀有            # 全球狩獵(場主 4 級):歐洲/亞洲/大洋洲/日本/美洲和西印度群島
    python hunt_auto.py blue 活動狩獵 一般        # 活動券;期間限定狩獵 一般 = 一年一次只開兩天的場地(位置在地圖上找)
選項:--no-last-keep(最後一次抓到不合也放生)、--wait-lock 10(分鐘)
結束代碼:0 完成  1 遊戲被占用(別人的 lock)  2 畫面認不得/中途出錯(已存截圖,lock 已刪)
          3 小屋已滿(遊戲不讓狩獵,不扣券)  4 沒有該券(不自動買券)
規則:
- 用該帳號的 lock(busy.lock / busy_money.lock,內容「狩獵(自動)」),跑完刪;有別人新鮮的 lock 就等,等不到就略過。
- 永不看廣告(+1 次機會的視窗一律按不要/關掉)、不買券、不花真錢。
- 結束時回到豬豬小屋、不留開著的面板。結果寫進 farm_history.md / money_history.md:「- YYYY-MM-DD HH:MM (狩獵)…」
- 畫面上的 星數/挑食/放牧 用截圖(星星顏色計數)+ Windows OCR 讀;留下的豬進貨後從記憶體讀 bType 得到品種。
- 小屋滿(飼養頭數 n/n)時遊戲不讓狩獵(不扣券)。2026-12-15 起 BLUE 由 hourly.py 自動巡場在「進貨前」呼叫
  (--in-lock --max-min 6,用巡場自己的 busy.lock);預約檔(--reserve / hunt_reserve_*.json)機制已拿掉。
  手動跑時小屋滿可加 --wait-slot N(每分鐘看一次,有空位才開始)。
"""
import argparse, datetime, json, os, re, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("account", choices=("blue", "money"))
ap.add_argument("field")
ap.add_argument("ticket")
ap.add_argument("--no-last-keep", action="store_true")
ap.add_argument("--want", default="", help="只抓這幾種 pNo,逗號分隔(集章活動的指定豬,event_stamps.py);抓到別的放生")
ap.add_argument("--wait-lock", type=float, default=10, help="別人的 lock 最多等幾分鐘")
ap.add_argument("--dry", action="store_true")
ap.add_argument("--force", default="", help="測試用:每一繩的指令,逗號分隔。miss=故意丟空、release=瞄最不需要的顏色,"
                "抓到且新圖鑑機率 0 才放生(否則照常留)、auto=照計畫。例:release,miss,auto")
ap.add_argument("--in-lock", action="store_true",
                help="由 hourly.py 在自己的 busy.lock 底下呼叫:不建/不刪 lock;出錯只記「狩獵失敗」不寫需要AI")
ap.add_argument("--max-min", type=float, default=15, help="狩獵本身最多幾分鐘(超過就停手、等這輪結束、回小屋)")
ap.add_argument("--wait-slot", type=float, default=0, help="小屋滿時最多等幾分鐘有空位(每分鐘看一次小屋頭數,不拿 lock)")
ap.add_argument("--buy-normal", action="store_true",
                help="2026-12-15 使用者同意:NORMAL 券是 0 時用 pt 買 1 張")
ap.add_argument("--buy-special", action="store_true",
                help="2026-12-25 使用者同意:SPECIAL 券是 0 時用 10000pt 買 1 張(只有 BLUE;每週上限在 hunt_daily.SPECIAL_WEEKLY_BUY)")
ap.add_argument("--mushroom", default="", choices=["", "肉色", "灰色", "米色", "粉紅色", "白色"],
                help="2026-12-25 使用者同意:在「使用道具」畫面用這個顏色的彩色蘑菇(hunt_plan.mushroom_picks 選的)")
ap.add_argument("--apple", default="", choices=["", "紅蘋果", "青蘋果"], help="在「使用道具」畫面用蘋果:這一場只出現母豬 / 公豬(hunt_plan.apple_pick 選的)")
ap.add_argument("--buy-check", choices=["NORMAL", "SPECIAL"], default="",
                help="測試用:走到購買視窗、核對內容後關掉,不按購買")
A = ap.parse_args()
MONEY = A.account == "money"
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
if sys.stdout is None:                      # pythonw(排程)→ 輸出只寫 log
    sys.stdout = sys.stderr = open(os.devnull, "w")
else:
    sys.stdout.reconfigure(encoding="utf-8")

import cv2                                  # noqa: E402
import numpy as np                          # noqa: E402
import clean as C                           # noqa: E402
import event_pigs                           # noqa: E402
import hunt_plan                            # noqa: E402

HERE = C.HERE
NAME = "賺錢號" if MONEY else "BLUE"
LOCK = os.path.join(HERE, "busy_money.lock" if MONEY else "busy.lock")
LOCK_TEXT = "狩獵(自動)"
HIST = os.path.join(HERE, "money_history.md" if MONEY else "farm_history.md")
SUF = "_money" if MONEY else ""
LOG = os.path.join(HERE, "logs", f"hunt_auto{SUF}.log")
OBS = os.path.join(HERE, "logs", "hunt_obs.jsonl")      # 畫面讀到的 星數/挑食/放牧 ↔ 進貨後的 bType(累積用來校正)
SHOTS = os.path.join(HERE, "captures", "hunt")
TMP = os.path.join(os.environ.get("TEMP", HERE), f"hunt_ocr{SUF}.png")

# 900x1600 座標(2026-12-15 MuMu BLUE 實測)
TAB_BREED, TAB_PEN = (110, 205), (335, 205)
BTN_STOCK, BTN_HUNT = (450, 365), (450, 1050)        # 養殖中心 → 進貨小豬 → 小豬狩獵
MAP_CLOSE = (745, 350)                                # 小豬狩獵地圖右上 ×
FIELD_POS = {"草原": (635, 1045), "山林": (250, 890), "活動狩獵": (682, 733)}      # 活動狩獵 = 特別活動狩獵(一般級),用 EVENT 券
# 2026-12-21 全球狩獵(場主 4 級):地圖「全球狩獵」飛機 → 世界地圖(可左右捲,捲動位置不固定)→ 點地區圓圖 → 選券視窗
# (視窗版面跟草原相同,標題「全球狩獵(歐洲)」)。地區由左到右:歐洲、亞洲、大洋洲、日本、美洲和西印度群島。
GLOBAL_POS = (605, 1200)
GLOBAL_ORDER = ["歐洲", "亞洲", "大洋洲", "日本", "美洲和西印度群島"]
GLOBAL_OCR = {"歐洲": ("歐洲", "欧洲"), "亞洲": ("亞洲", "亚洲"), "大洋洲": ("大洋洲", "洋洲"), "日本": ("日本",),
              "美洲和西印度群島": ("美洲", "西印")}     # 標籤 OCR 實測:「西印島」;歐洲/大洋洲常讀不到
# 地圖是一整張圖,各地區相對位置固定 → 任一讀得到的標籤當錨點,算出目標圓圖。
# GLOBAL_DX = 標籤中心 x 相對「亞洲」標籤;GLOBAL_DY = 標籤中心 y(標籤字中心);圓圖在標籤上方約 80px。
GLOBAL_DX = {"歐洲": -310, "亞洲": 0, "大洋洲": 170, "日本": 396, "美洲和西印度群島": 849}
GLOBAL_TPL = {"歐洲": "europe", "亞洲": "asia", "大洋洲": "oceania", "日本": "japan", "美洲和西印度群島": "america"}
GLOBAL_TAP_Y = {"歐洲": 635, "亞洲": 705, "大洋洲": 1125, "日本": 650, "美洲和西印度群島": 610}
TICKET_POS = {"NORMAL": (305, 985), "SPECIAL": (590, 985), "EVENT": (450, 985)}
DLG_CLOSE = (740, 540)                                # 選券視窗右上 ×
BADGE_CX = {"NORMAL": 146, "SPECIAL": 402, "EVENT": 657}      # 地圖下方券上的紅色數字徽章中心 x(y 1302~1353)
PEN_SIGN = (370, 1250, 540, 1300)                     # 小屋「飼養頭數 7/7 頭」


def log(msg):
    line = time.strftime("%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def shot(img, name):
    path = os.path.join(SHOTS, time.strftime(f"%m%d_%H%M%S_{A.account}_{name}.png"))
    if img is not None:
        C.imwrite(path, img)
    return path


# ---------- lock ----------
def lock_owner():
    if not os.path.exists(LOCK) or time.time() - os.path.getmtime(LOCK) >= 1800:
        return None
    try:
        return open(LOCK, encoding="utf-8-sig").read().strip() or "?"
    except OSError:
        return "?"


def take_lock():
    end = time.time() + A.wait_lock * 60
    while True:
        who = lock_owner()
        if who is None:
            break
        if time.time() > end:
            log(f"遊戲被占用({who}),等了 {A.wait_lock:g} 分鐘,這次略過")
            return False
        time.sleep(10)
    with open(LOCK, "w", encoding="utf-8") as f:
        f.write(LOCK_TEXT)
    return True


def touch_lock():
    if os.path.exists(LOCK):
        os.utime(LOCK, None)


def drop_lock():
    """只刪自己的 lock。"""
    try:
        if open(LOCK, encoding="utf-8-sig").read().strip() == LOCK_TEXT:
            os.remove(LOCK)
    except OSError:
        pass


# ---------- OCR ----------
def ocr(img, box=None, scale=2):
    """回傳 [(x, y, w, h, 去空白文字)],座標換回整張畫面。"""
    x0, y0 = (box[0], box[1]) if box else (0, 0)
    c = img[box[1]:box[3], box[0]:box[2]] if box else img
    if scale != 1:
        c = cv2.resize(c, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    C.imwrite(TMP, c)
    r = None
    for _ in range(2):
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(HERE, "ocr_boxes.ps1"), "-img", TMP],
                           capture_output=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            break
        time.sleep(1)
    out = []
    for line in r.stdout.decode("utf-8-sig", "ignore").replace("\r", "").splitlines():
        m = re.match(r"(-?\d+),(-?\d+),(\d+),(\d+)\t(.*)$", line)
        if m:
            x, y, w, h = (int(v) / scale for v in m.groups()[:4])
            out.append((int(x0 + x), int(y0 + y), int(w), int(h), re.sub(r"\s+", "", m.group(5))))
    return out


def text_of(boxes):
    return "|".join(b[4] for b in boxes)


def find_text(boxes, *words):
    """依 words 順序找;先找整格完全相同的字,再找包含(單字如「好」「是」只認完全相同,免得點到「不好」)。"""
    for w in words:
        for b in boxes:
            if b[4] == w:
                return b[0] + b[2] // 2, b[1] + b[3] // 2
        if len(w) >= 2:
            for b in boxes:
                if w in b[4] and not b[4].startswith("不" + w[:1]):
                    return b[0] + b[2] // 2, b[1] + b[3] // 2
    return None


_TPL = {}


def btn(img, *names, th=0.9):
    """按鈕樣板(templates\\btn_*.png,MuMu 實測 0.99):好=btn_yes 不好=btn_no OK=btn_ok 開始=btn_start ×=btn_x。
    大按鈕上的字 Windows OCR 常讀不到,所以按鈕一律先用樣板。"""
    for n in names:
        if n not in _TPL:
            _TPL[n] = C.imread(os.path.join(C.TPL, n + ".png"))
        t = _TPL[n]
        if t is None or img is None:
            continue
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED))
        if v >= th:
            return loc[0] + t.shape[1] // 2, loc[1] + t.shape[0] // 2
    return None


def number_in(img, box):
    t = text_of(ocr(img, box, 3))
    t = t.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1")
    m = re.search(r"\d+", t)
    return int(m.group()) if m else None


# ---------- 畫面 ----------
def screen():
    for _ in range(3):
        img = C.screen()
        if img is not None:
            return img
        time.sleep(1)
    raise RuntimeError("截圖失敗")


def on_pen(img):
    return C.pen_tab(img) is not None if C.TPL_TAB is not None else False


def pen_count(img):
    """小屋「飼養頭數 n/m 頭」→ (n, m) 或 None。"""
    t = text_of(ocr(img, PEN_SIGN, 3)).replace("I", "1").replace("l", "1")
    m = re.search(r"(\d+)/(\d+)", t)
    return (int(m.group(1)), int(m.group(2))) if m else None


def back_pen():
    if not go_pen():
        raise RuntimeError("回不到豬豬小屋(畫面可能還開著狩獵面板)")


YES_POS, NO_POS = (330, 1080), (570, 1080)   # 狩獵成功「要選這頭小豬嗎?」好=留(進貨) 不好=放生
AD_CLOSE = (317, 987)                 # 「沒有收穫。。看影片最後還有一次機會」左邊「關閉」(右邊是收看影片,絕不點)


def _in_game_fixed(self, img):
    """hunt.Vision.in_game 的修正版:原本用碼錶區整塊平均亮度 >165 判斷沒變暗,
    但山林背景是樹,正常也只有 155 → 一直判成不在狩獵。改看碼錶右邊淺黃「還有 N 秒」標籤
    (實測:正常 206、跳視窗變暗 137)。只在本腳本程序內替換,不改 hunt.py。"""
    # 2026-12-21 亞洲(黃色天空背景)碼錶樣板只有 0.871(草原/大洋洲 0.97~1.0)→ 門檻 0.9 改 0.8;變暗由下面亮度判斷
    if self.find(img[150:320, 480:680], "stopwatch", 0.8) is None:
        return False
    return img[200:280, 640:840].mean() > 175


import hunt                                   # noqa: E402
hunt.Vision.in_game = _in_game_fixed


def in_hunt(img):
    """狩獵進行中(右上碼錶、畫面沒變暗)。這時任何點擊放開都等於丟繩 → 收尾時絕不點。"""
    global _VIS
    if _VIS is None:
        digits(np.zeros((10, 10, 3), np.uint8))
    return _VIS.in_game(img)


def go_pen():
    """關掉狩獵相關面板,回到豬豬小屋分頁。狩獵中也安全(2026-12-15 出錯收尾時亂點 → 放生了新豬、繩子被點掉):
    - 正在狩獵:只等,不點(計時器到 0 遊戲會自己丟)
    - 狩獵成功「要選這頭小豬嗎?」:按「好」(留下,不會損失;不知道該不該留時留下比放生安全)
    - 看影片再一次機會:按「關閉」"""
    end = time.time() + 120
    while time.time() < end:
        img = screen()
        if in_hunt(img):
            time.sleep(1); continue
        boxes = ocr(img)
        t = text_of(boxes)
        if "飼養頭數" in t and "放牧場" in t:
            return True
        if "要選這頭" in t or ("成功" in t and "筆記" in t):
            C.tap(*(btn(img, "btn_yes") or YES_POS)); time.sleep(2); continue
        if "影片" in t:
            C.tap(*(find_text(boxes, "關閉") or AD_CLOSE)); time.sleep(2); continue
        if "一次會消費" in t or "可以練習狩獵" in t:   # 選券/練習場視窗:地圖的 × 被它蓋住,點了沒用 → 先關視窗
            C.tap(*DLG_CLOSE); time.sleep(1.2); continue
        p = btn(img, "btn_ok", "btn_no") or find_text(boxes, "OK", "不要", "取消", "關閉")
        if p:
            C.tap(*p); time.sleep(1.5); continue
        x = btn(img, "btn_x", th=0.85)
        if x:                                   # 小豬狩獵地圖 / 進貨小豬 / 排名面板 的 ×
            C.tap(*x); time.sleep(1.2)
        C.tap(*TAB_PEN); time.sleep(2)
    return "飼養頭數" in text_of(ocr(screen()))


# ---------- 狩獵中(瞄準)----------
class ColorAim:
    """mumu_hunt 的記憶體瞄準,加上「瞄哪個顏色」(2026-12-29 改)。
    豬每 1.4 秒換一次方向,每段只有約 0.3 秒能丟 → 一繩大約有 3 個時機(計時器剩 4.8、3.4、2.0 秒)。
    只等價值最高的顏色(hunt_plan.Odds:場上剩的顏色 × 剩幾繩);時間內沒有下一個時機了,才照價值往下挑。
    以前只丟走得慢的豬、第三個時機就隨便丟 → 場上有想要的顏色時,211 繩有 31 繩丟到沒用的、54 繩丟到第二順位。"""
    # 丟的條件:橫、直最快幾 px/秒、離樹葉多遠(橫、直 px)、大約多容易套到。走得快的沒有比較難套(12-15~12-29:23/24)
    # 後三種只在最後一個時機用。看的是繩圈中心:中心不在樹上、只有邊緣碰到樹葉 7 繩全中,中心在樹上 8 繩只中 1 繩(2027-01-02 量的)
    TRY = ((500, 260, 150, 70, 1), (9999, 9999, 100, 45, 0.9), (9999, 9999, 25, 20, 0.8), (9999, 9999, 0, 0, 0.12))
    LAST = 1.2                                # 剩不到這麼久才開始的時機不等(計時器到 0 遊戲會自己丟掉)

    def __init__(self, plan):
        import mumu_hunt as MH
        from mumu_mem import pid
        from mumu_dev import Touch, PigFinder
        self.MH, self.plan = MH, plan
        self.p = pid()
        self.touch = Touch()
        self.finder = PigFinder(self.p)
        self.vis = MH.hunt.Vision()
        self.nodes, self.stream, self.trees = [], None, None
        self.colors, self.gain = [], {}
        self.orig = MH.choose, MH.LEVELS
        MH.choose = self.choose

    def node_color(self, n):
        from mumu_mem import read
        tex = read(self.p, n + 0x511, 16).split(b"\0")[0].decode(errors="ignore")
        m = re.fullmatch(r"pig(\d+)_\d+\.png", tex)
        return hunt_plan.color_of_sprite(int(m.group(1))) if m else None

    def refresh(self):
        from mumu_dev import Stream
        nodes = self.finder.find()
        mv = self.finder.moving(nodes)
        for _ in range(4):
            if mv:
                break
            self.finder.learn()
            nodes = self.finder.find(full=True)
            mv = self.finder.moving(nodes)
        if mv != self.nodes or self.stream is None:
            if self.stream:
                self.stream.close()
            self.nodes = mv
            self.stream = Stream(self.p, mv) if mv else None
            time.sleep(0.3)
        self.colors = [self.node_color(n) for n in self.nodes]
        return self.colors

    low = False                               # --force release:反過來瞄最不需要的顏色

    def weigh(self, ropes):
        """還有 ropes 繩(含這一繩)時,套到場上每個顏色比落空多值多少。"""
        o = hunt_plan.odds(self.plan)
        miss = o.best(o.known(self.colors), ropes - 1)[0]
        self.gain = {c: (v - miss) * (-1 if self.low else 1) for c, v in o.order(self.colors, ropes)}

    def pick(self, states, color, now, trees, vx, vy, rx, ry, p):
        """這一刻能丟的、這個顏色的豬(mumu_hunt.choose 挑最好瞄的);沒有 → None。"""
        self.MH.LEVELS = [(-99, vx, vy, rx, ry)]
        return self.orig[0]([s if j < len(self.colors) and self.colors[j] == color else None for j, s in enumerate(states)],
                            now, trees if rx else None)

    def choose(self, states, now, trees, rem=10.0):
        """rem = 計時器還有幾秒(照截圖算;真正放開約再晚 0.3 秒)。"""
        SEG = self.MH.SEG
        nxt = {}                              # 每個顏色最快的下一個時機:這一段的 0.25 秒起,過了就等下一段
        for j, s in enumerate(states):
            if s and j < len(self.colors):
                t = s["b"] + 0.25 + (SEG if now >= s["b"] + 0.25 else 0)
                nxt[self.colors[j]] = min(t, nxt.get(self.colors[j], t))
        best = None
        for c in sorted(nxt, key=lambda c: -self.gain.get(c, 0)):
            g = max(self.gain.get(c, 0), 0) + 1e-6
            if best and best[0] >= g:
                break
            for i, how in enumerate(self.TRY):
                p = self.pick(states, c, now, trees, *how)
                if p:
                    if best is None or g * how[-1] > best[0]:
                        best = g * how[-1], p
                    break
                if i == 0 and nxt[c] < now + rem - self.LAST:
                    return None               # 還等得到
        return best and best[1]

    def throw(self, img, t_img, ropes):
        MH = self.MH
        h = MH.Hunter.__new__(MH.Hunter)       # 借用 Hunter.throw(只用到下面這些欄位)
        h.stream, h.nodes, h.trees, h.touch = self.stream, self.nodes, MH.tree_mask(img), self.touch
        self._trees = h.trees
        self.weigh(ropes)
        timer = self.vis.timer(img)
        end = t_img + (4.0 if timer is None else timer)
        # 迴圈到剩 0.8 秒為止(+0.3 抵掉 Hunter.throw 自己留的);到時候還沒丟就直接丟,計時器到 0 = 浪費一繩
        rec = MH.Hunter.throw(h, None, end - t_img + 0.3, t_img)
        self.stream = h.stream                 # 沒資料時 Hunter.throw 會關掉 → 下一圈 refresh 重開
        if rec is None and 0.4 < end - time.time() < 1.2:
            rec = self.force_throw()
        if rec is not None:
            rec["color"] = self.colors[rec["pig"]] if 0 <= rec["pig"] < len(self.colors) else None
        return rec

    def force_throw(self):
        """快沒時間仍沒有安全時機:直接瞄「預測點瞄得到」的豬(顏色照價值,同色挑慢的)。"""
        MH = self.MH
        if not self.stream:
            return None
        T, P = self.stream.history(1.0)
        if T is None or len(T) < 6:
            return None
        k = max(0, len(T) - 10)
        dt = max(1e-3, T[-1] - T[k])
        best = None
        for j in range(P.shape[1]):
            a, b = P[-1, j], P[k, j]
            v = (a - b) / dt
            lag = MH.CFG["FLIGHT"] + (time.time() - T[-1])
            aim = MH.to_screen(a + v * lag)
            if not MH.reachable(aim):
                continue
            sp = float(np.hypot(*v))
            m = getattr(getattr(self, "_trees", None), "mask", None)
            tree = 1 if (m is not None and MH.hunt.leaf_near(aim, m, 100, 45)) else 0
            pref = -self.gain.get(self.colors[j] if j < len(self.colors) else None, 0)
            key = (tree, pref, sp - aim[1] / 10)       # 不靠樹 > 顏色 > 慢、靠近畫面下方(前景,較少被擋)
            if best is None or key < best[0]:
                best = (key, j, aim)
        if best is None:
            return None
        _, j, aim = best
        fx, fy = MH.ring_to_finger(aim)
        self.touch.send(" ; ".join([self.touch.down_cmd(*MH.PRESS_AT), self.touch.move_cmd(fx, fy), self.touch.up_cmd(fx, fy)]))
        log(f"快沒時間,直接丟:豬{j} 靠樹 {best[0][0]} 瞄 ({aim[0]:.0f},{aim[1]:.0f})")
        return dict(pig=j, aim=[float(aim[0]), float(aim[1])], forced=True)

    def throw_miss(self, img, t_img):
        """測試用:故意丟到離所有豬最遠的點(判定時刻 0.65 秒後的位置也算進去)。"""
        MH = self.MH
        deadline = t_img + (self.vis.timer(img) or 4.5) - 0.5
        while time.time() < deadline:
            T, P = self.stream.history(1.0)
            if T is None or len(T) < 10:
                time.sleep(0.05); continue
            k = max(0, len(T) - 10)
            dt = max(1e-3, T[-1] - T[k])
            pts = []
            for j in range(P.shape[1]):
                a, b = P[-1, j], P[k, j]
                pts.append(MH.to_screen(a)); pts.append(MH.to_screen(a + (a - b) / dt * 0.8))
            x0, y0, x1, y1 = MH.RING_LIMIT
            best = None
            for gx in np.linspace(x0 + 20, x1 - 20, 9):
                for gy in np.linspace(y0 + 20, y1 - 20, 9):
                    d = min(np.hypot(gx - p[0], gy - p[1]) for p in pts)
                    if best is None or d > best[0]:
                        best = (d, gx, gy)
            d, gx, gy = best
            fx, fy = MH.ring_to_finger(np.array([gx, gy]))
            self.touch.send(" ; ".join([self.touch.down_cmd(*MH.PRESS_AT), self.touch.move_cmd(fx, fy), self.touch.up_cmd(fx, fy)]))
            log(f"故意丟空:瞄 ({gx:.0f},{gy:.0f}),離最近的豬 {d:.0f}px")
            return dict(pig=-1, color=None, aim=[float(gx), float(gy)], miss=True)
        return None

    def close(self):
        self.MH.choose, self.MH.LEVELS = self.orig
        if self.stream:
            self.stream.close()
        self.touch.close()


def after_throw(aim, sec=5.0):
    """丟完等結果。沒套到 → 等換成新的一繩才回傳 True;畫面變了(成功視窗、看影片)→ False。
    2027-01-02:沒套到時計時器先停在丟的那一刻(約 2.0 秒),過一下才跳回 10 秒。以前直接拿停住的數字,
    以為快沒時間 → 6 次落空後的下一繩全都提早亂丟(其實還剩 8.8 秒)。"""
    t0, first = time.time(), None
    while time.time() - t0 < sec:
        img = screen()
        if not aim.vis.in_game(img):
            return False
        t = aim.vis.timer(img)
        if first is None:
            first = t
        elif t is not None and (t > first + 0.5 or t < first - 0.3):      # 跳回去了;或在倒數 = 已經是新的一繩
            return True
        time.sleep(0.1)
    return True


# ---------- 狩獵成功畫面 ----------
STAR_BOX = (320, 440, 580, 545)     # 「狩獵成功」標題下 5 格星星(實心 粉紅 BGR≈120,130,230;空 BGR≈130,190,210)


CARD = (slice(420, 1000), slice(150, 760))      # 成功視窗裡面(星星到筆記那格),不含後面的場地


def settled(img, sec=4.0):
    """等成功視窗不動了才回傳畫面。「當月限定豬種獲得!!」標籤從很大縮到右上角,途中會蓋住星星和放牧那格
    (2027-01-02 19:06 BLUE:★3 只看到 2 顆,對不上任何一種 → 收過的金絲雀豬被當成新豬留下,佔一格又花一張券)。"""
    t0 = time.time()
    while time.time() - t0 < sec:
        time.sleep(0.4)
        last, img = img, screen()
        if img is last or (cv2.absdiff(img[CARD], last[CARD]).max(axis=2) > 25).mean() < 0.002:
            break
    return img


# 抓到的那頭豬的身體顏色(BGR;2026-12-22 用 50 張成功畫面量的,每種顏色都是固定值)。野色還沒抓到過
PIG_BOX = (415, 590, 485, 640)
PIG_BGR = {"灰色": (173, 201, 209), "白色": (196, 224, 237), "米色": (150, 191, 227), "粉紅色": (217, 219, 242), "肉色": (189, 217, 240)}


def pig_color(img, box=PIG_BOX):
    """成功畫面上那頭豬的顏色;認不得 → None(呼叫端用瞄準的顏色)。
    2026-12-22:以前只記瞄準的顏色,繩子套到旁邊那頭時就判錯(12-22 18:38 瞄白色,實際是灰色)。"""
    x0, y0, x1, y1 = box
    u, n = np.unique(img[y0:y1, x0:x1].reshape(-1, 3), axis=0, return_counts=True)
    if n.max() < 0.3 * n.sum():
        return None
    b = [int(v) for v in u[n.argmax()]]
    d, name = min((max(abs(p - q) for p, q in zip(b, c)), k) for k, c in PIG_BGR.items())
    return name if d <= 3 else None


def count_stars(img, box=STAR_BOX):
    """實心星星個數。2026-12-15 練習場 ★1 實測:實心 HSV(3,122,230)、空心 HSV(23,97,210)。
    2026-12-22:活動狩獵的實心星星是藍色 HSV(97,124,216),只認粉紅時星級全讀不到。"""
    x0, y0, x1, y1 = box
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 90, 170), (10, 255, 255)) | cv2.inRange(hsv, (170, 90, 170), (180, 255, 255)) \
        | cv2.inRange(hsv, (88, 90, 170), (106, 255, 255))
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    k = sum(1 for i in range(1, n) if 120 <= st[i][4] <= 2500 and 12 <= st[i][2] <= 50 and 12 <= st[i][3] <= 50)
    return k or None


def pig_sex(img):
    """成功畫面左邊的圓圈:藍「雄」/ 紅「雌」;認不得 → None。2026-12-29:字太小 OCR 一直讀不到,改數顏色(180 張都分得出來)。"""
    b, g, r = (img[440:560, 130:260, i].astype(int) for i in range(3))
    m, f = int(((b > 170) & (r < 60)).sum()), int(((r > 200) & (b < 140) & (g < 110)).sum())
    return "♂" if m > 1000 > f else "♀" if f > 1000 > m else None


def read_result(img, boxes):
    """狩獵成功畫面 → dict(rare, picky, exer, sex, chances_left, text)。
    版面(練習場實測):★ 在標題下、放牧格「不用放牧」、筆記格「不挑食」、性別徽章「雄/雌」、右下「還有 N 次」。"""
    t = text_of(boxes)
    picky = "有點挑食" if "有點挑食" in t else ("不挑食" if "不挑食" in t else ("挑食" if "挑食" in t else None))
    if any(w in t for w in ("不用放牧", "不需放牧", "免放牧", "不需要放牧", "不可放牧", "禁止放牧")):
        exer = False
    elif any(w in t for w in ("需要放牧", "必須放牧", "要放牧")):
        exer = True
    else:
        exer = None
    return dict(rare=count_stars(img), picky=picky, exer=exer, sex=pig_sex(img), chances_left=chances_left(img), text=t[:300])


_VIS = None


def digits(region):
    """遊戲數字字型(templates\\digits,hunt.Vision 讀連續數/計時器用的)。"""
    global _VIS
    if _VIS is None:
        import hunt
        _VIS = hunt.Vision()
    s = _VIS._read_number(region)
    return int(s) if s else None


def chances_left(img):
    """右下「還有 N 次」(成功畫面 = 還能再丟幾繩;狩獵中 = 含這一繩。2026-12-29:172 張都讀對)。"""
    return digits(img[1320:1395, 720:800])


def badge_count(img, cx):
    """券的紅色徽章白色數字 → 反白後用數字樣板讀(BLUE 8/4/9 實測讀對)。"""
    g = cv2.cvtColor(img[1302:1353, cx - 24:cx + 24], cv2.COLOR_BGR2GRAY)
    m = np.where(g > 215, 0, 255).astype(np.uint8)
    return digits(cv2.resize(cv2.cvtColor(m, cv2.COLOR_GRAY2BGR), None, fx=1.6, fy=1.6))


# 「使用道具」畫面(2026-12-25 BLUE 實看):上排 蝸牛/紅蘋果/青蘋果、下排 5 個彩色蘑菇,左上角咖啡色徽章 = 個數
ITEM_BADGE = {"蝸牛": (242, 805), "紅蘋果": (411, 805), "青蘋果": (579, 805),
              "肉色": (197, 980), "灰色": (310, 980), "米色": (422, 980), "粉紅色": (534, 980), "白色": (647, 980)}
APPLE_POS = {"紅蘋果": (450, 870), "青蘋果": (614, 870)}
MUSHROOM_POS = {"肉色": (225, 1040), "灰色": (337, 1040), "米色": (450, 1040), "粉紅色": (562, 1040), "白色": (674, 1040)}


def item_count(img, name):
    """道具畫面一種道具的個數;讀不到 → None。"""
    cx, cy = ITEM_BADGE[name]
    return item_digits(cv2.cvtColor(img[cy - 16:cy + 17, cx - 26:cx + 27], cv2.COLOR_BGR2GRAY))


def read_items(img):
    """道具畫面每種道具的個數 {名稱: 數字};任何一個讀不到 → None(不存,免得記錯)。"""
    out = {name: item_count(img, name) for name in ITEM_BADGE}
    return out if all(v is not None for v in out.values()) else None


def item_taken(before, after, name):
    """點了道具後選到了沒:徽章的個數少 1(2026-12-26 實看:選取只有這個數字會變,圖示本身不變)。
    個數讀不到 → 看徽章有沒有變。"""
    a, b = item_count(before, name), item_count(after, name)
    if a is not None and b is not None:
        return b == a - 1
    cx, cy = ITEM_BADGE[name]
    d = cv2.absdiff(before, after)[cy - 16:cy + 17, cx - 26:cx + 27].max(axis=2)
    return int((d > 40).sum()) > 40


def item_glyphs(g):
    """徽章灰階圖 → 由左到右每個數字的 24×20 去背圖(高度縮成 24、寬度照比例置中)。"""
    m = (g > 170).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for x, y, w, h in sorted((tuple(st[i][:4]) for i in range(1, n) if 14 <= st[i][3] <= 26 and st[i][4] >= 20)):
        c = cv2.resize(m[y:y + h, x:x + w] * 255, (max(1, min(20, round(w * 24 / h))), 24), interpolation=cv2.INTER_AREA)
        k = np.zeros((24, 20), np.uint8)
        x0 = (20 - c.shape[1]) // 2
        k[:, x0:x0 + c.shape[1]] = c
        out.append(k)
    return out


_ITEM_TPL = {}


def item_digits(g):
    """咖啡底白字的小徽章 → 數字;認不得 → None(樣板 templates\\items\\N.png)。"""
    if not _ITEM_TPL:
        for d in range(10):
            t = C.imread(os.path.join(C.TPL, "items", f"{d}.png"))
            if t is not None:
                _ITEM_TPL[d] = t[:, :, 0]
    s = ""
    for k in item_glyphs(g):
        v, d = max((float(cv2.matchTemplate(k, t, cv2.TM_CCOEFF_NORMED)[0][0]), d) for d, t in _ITEM_TPL.items())
        if v < 0.6:
            return None
        s += str(d)
    return int(s) if s else None


def use_item(img, name):
    """點一下蘑菇(顏色)或蘋果;個數少 1(選取)而且「開始」還在 → True。前後各留一張圖。
    2026-12-26:原本看整個道具區的變化 > 300 點,實際只變 206 點(1 → 0)→ 蘑菇有用到卻判成沒選取,改看個數。"""
    C.tap(*{**MUSHROOM_POS, **APPLE_POS}[name]); time.sleep(1.0)
    img2 = screen(); shot(img2, "mushroom")
    ok = item_taken(img, img2, name) and btn(img2, "btn_start") is not None
    log(f"點{name}{'' if name in APPLE_POS else '蘑菇'}:個數 {item_count(img, name)} → {item_count(img2, name)},{'已選取' if ok else '沒看到選取'}")
    return ok


# 2026-12-25 使用者:蘑菇成功後把蝸牛和大套索也加入。只跟蘑菇一起用在難抓場地(場上同色,套索變大也不會套錯顏色),
# 只用手上有的,不買。一次只多試一種:沒落空 → ok、落空 2 次以上或沒抓到 → bad(停用)、落空 1 次 → 下次再試。
AIDS = ("蝸牛", "大套索")
SNAIL_POS = (275, 865)
LASSO_NEXT, LASSO_PREV, LASSO_BADGE = (683, 632), (217, 632), (358, 529)


def hunt_state(acc=None):
    try:
        return json.load(open(os.path.join(HERE, f"hunt_state_{acc or A.account}.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def aids_to_use(st, items):
    """這次要用的輔助道具:蘑菇已確認生效(mushroom_fail == 0)才開始;ok 的全部 + 第一個還沒試過的。"""
    if st.get("mushroom_fail") != 0:
        return []
    out = []
    for a in AIDS:
        state = (st.get("aids") or {}).get(a)
        if state == "bad" or items.get(a, 1 if a == "大套索" else 0) <= 0:
            continue
        out.append(a)
        if state != "ok":
            break
    return out


def judge_aids(used, aids, throws, caught):
    """狩獵結束後更新 aids 狀態 {名稱: ok/bad};回傳新的 dict。"""
    aids = dict(aids or {})
    test = [a for a in used if aids.get(a) != "ok"] or list(used)
    miss = throws - caught
    if used and (miss >= 2 or (throws and not caught)):
        aids.update({a: "bad" for a in test})
    elif used and throws and miss == 0:
        aids.update({a: "ok" for a in test})
    return aids


def lasso_count(img):
    """上方套索格的個數:∞(普通套索)→ None、讀不到 → -1。"""
    cx, cy = LASSO_BADGE
    g = cv2.cvtColor(img[cy - 16:cy + 17, cx - 28:cx + 29], cv2.COLOR_BGR2GRAY)
    n, _, st, _ = cv2.connectedComponentsWithStats((g > 170).astype(np.uint8))
    if any(st[i][4] >= 20 and st[i][2] > 1.2 * st[i][3] for i in range(1, n)):   # 橫的 = ∞(數字都是直的)
        return None
    n = item_digits(g)
    return -1 if n is None else n


def pick_lasso():
    """按右箭頭換到手上有的大套索 → 個數;沒有 → 換回普通套索(∞),回傳 0。絕不停在 0 個的套索上。"""
    for arrow in (LASSO_NEXT, LASSO_PREV):
        for _ in range(4):
            C.tap(*arrow); time.sleep(0.8)
            n = lasso_count(screen())
            if n is None:
                return 0
            if n > 0 and arrow == LASSO_NEXT:
                return n
    log("套索換不回普通的")
    return 0


def add_aids(before, color, want, items):
    """蘑菇選好後加上輔助道具;蘑菇被取消就重點蘑菇、那個道具停用。回傳 (真的用到的, 要停用的)。
    蘑菇還選著嗎 = 徽章的個數還是比原本少 1。2026-12-29:以前比圖示,圖示會上下晃 → 12-27、12-29 沒取消也判成取消,
    又點一次反而真的取消,那兩場蘑菇白白沒用到。"""
    used, bad = [], []
    for a in want:
        img = screen()
        if a == "蝸牛":
            C.tap(*SNAIL_POS); time.sleep(1.0)
            now = screen()
            ok = item_taken(img, now, a)
        else:
            n = pick_lasso()
            now, ok = screen(), n > 0
            items[a] = max(0, n)
        kept = item_taken(before, now, color)
        log(f"加{a}:{'已選取' if ok else '沒選到'};蘑菇{'還在' if kept else '被取消'}")
        if not kept:
            bad.append(a)
            use_item(now, color)
        elif ok:
            used.append(a); items[a] = items.get(a, 1) - 1
    shot(screen(), "aids")
    return used, bad


def pig_nos():
    """記憶體 pig_data 裡本帳號現有的 no 集合(讀不到回傳 None)。"""
    try:
        import mumu_pig_state as PS
        from mumu_poop import ensure_root, heap_regions
        p = ensure_root()
        return {int(k) for k in PS.rows(p, heap_regions(p))}
    except Exception as e:                  # noqa: BLE001
        log(f"讀 pig_data 失敗:{e}")
        return None


def newest_pig(before, wait=10):
    """回到小屋後:等 pig_data 出現狩獵前沒有的 no → (no, bType, 品種名)。讀不到 → None,之後 hunt_daily.backfill 會補。
    2026-12-15:剛按「好」馬上讀會讀到舊的最大 no(把本小時買的愛迪生豬當成狩獵的),所以要比對狩獵前的集合。"""
    import mumu_pig_state as PS
    from mumu_poop import ensure_root, heap_regions
    end = time.time() + wait
    while time.time() < end:
        try:
            p = ensure_root()
            rs = PS.rows(p, heap_regions(p))
            new = [r for k, r in rs.items() if before is not None and int(k) not in before
                   and r.get("isAlive") in ("1", None)]
            if new:
                r = max(new, key=lambda r: int(r["no"]))
                b = PS.breeds().get(int(r["bType"]))
                return int(r["no"]), int(r["bType"]), (b["name"] if b else "?")
        except Exception as e:              # noqa: BLE001
            log(f"讀新豬品種失敗:{e}")
        time.sleep(3)
    log("進貨後沒在記憶體看到新豬(品種留空)")
    return None


# ---------- 主流程 ----------
def open_global_region(region):
    """小豬狩獵地圖 → 全球狩獵 → 找到地區圓圖(找不到就往那個方向拖地圖)→ 點圓圖。
    2026-12-21 19:42:OCR 讀地區標籤時好時壞(大洋洲在畫面上仍找不到)→ 改用圓圖樣板 templates\\global_*.png
    (實測:在畫面上 ≥0.99、不在 ≤0.6,門檻 0.85)。目標不在畫面 → 用看得到的地區 + GLOBAL_DX 相對位置決定拖哪邊。"""
    C.tap(*GLOBAL_POS); time.sleep(2)
    want = GLOBAL_ORDER.index(region)
    for i in range(6):
        img = screen()
        if i == 0 and "全球狩" not in text_of(ocr(img, (150, 300, 750, 400))):
            shot(img, "global0")
            raise RuntimeError("沒進到全球狩獵地圖")
        seen = {}
        for r in GLOBAL_ORDER:
            t = _TPL.get("g_" + r)
            if t is None:
                t = _TPL["g_" + r] = C.imread(os.path.join(C.TPL, f"global_{GLOBAL_TPL[r]}.png"))
            if t is None:
                continue
            _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[400:1300], t, cv2.TM_CCOEFF_NORMED))
            if v >= 0.85:
                seen[r] = (loc[0] + t.shape[1] // 2, 400 + loc[1] + t.shape[0] // 2, round(v, 2))
        log(f"全球狩獵地圖({i + 1}):看到 " + (", ".join(f"{r}{p[:2]}" for r, p in seen.items()) or "無"))
        if region in seen and 90 <= seen[region][0] <= 810:
            x, y, _ = seen[region]
            log(f"全球狩獵:點{region}({x},{y})")
            C.tap(x, y); time.sleep(1.8)
            return
        if region in seen:
            right = seen[region][0] > 450
        elif seen:
            r0, p = next(iter(seen.items()))
            right = p[0] + GLOBAL_DX[region] - GLOBAL_DX[r0] > 450   # 目標在畫面右邊外 → 地圖往左拖
        else:
            right = want >= 2
        # 拖動約 450px(實測 500px 手勢 ≈ 移 450~490px)
        if right:
            C.adb("shell", "input", "swipe", "650", "950", "250", "950", "800")
        else:
            C.adb("shell", "input", "swipe", "250", "950", "650", "950", "800")
        time.sleep(1.5)
    shot(screen(), "global1")
    raise RuntimeError(f"全球狩獵地圖找不到「{region}」")


MAP_AREA = (0, 400, 900, 1300)                        # 小豬狩獵地圖(標題和下面的券不算)


def new_on_map(img):
    """跟平常的地圖(templates\\hunt_map.png,縮一半)比,多出來最大那一塊的中心;沒有 → None。"""
    base, (x0, y0, x1, y1) = C.imread(os.path.join(C.TPL, "hunt_map.png")), MAP_AREA
    now = cv2.resize(img[y0:y1, x0:x1], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    if base is None or base.shape != now.shape:
        return None
    d = cv2.morphologyEx((cv2.absdiff(now, base).max(axis=2) > 40).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))
    n, _, st, mid = cv2.connectedComponentsWithStats(d)
    i = max(range(1, n), key=lambda k: st[k][4], default=0)
    return (x0 + int(mid[i][0] * 2), y0 + int(mid[i][1] * 2)) if i and st[i][4] >= 1500 else None      # 小的是旗子、驚嘆號


def is_limited(t):
    """選券視窗的字是不是期間限定狩獵場。平常的活動狩獵也寫「會出現月限定豬」,不能算。"""
    return "消費" in t and bool(re.search(r"限定|20\d\d年", t.replace("月限定", "")))


def open_limited(img):
    """點地圖上的期間限定狩獵場(只開兩天,位置沒看過),打開選券視窗;打不開 → raise。
    先試 hunt_state_<帳號>.json 的 limited_xy(上次點對的,或 AI 看圖後填的 [x, y];兩個帳號的地圖一樣,哪邊找到都能用),
    再找標籤的字(藝術字,讀到「限定」就算),最後試跟平常的地圖比多出來的那一塊。"""
    shot(img, "limited_map")
    p, new = find_text(ocr(img, MAP_AREA), "期間限定", "限定", "2026年", "2027年", "2028年"), new_on_map(img)
    told = [s["limited_xy"] for s in (hunt_state(), hunt_state("money" if A.account == "blue" else "blue")) if s.get("limited_xy")]
    log(f"期間限定狩獵:記過的 {told}、標籤 {p}、地圖多出來的 {new}")
    for x, y in told + ([p, (p[0], p[1] - 80)] if p else []) + ([new] if new else []):      # 圖在標籤上面約 80px
        C.tap(x, y); time.sleep(1.8)
        t = text_of(ocr(screen(), (100, 450, 800, 1200)))
        if is_limited(t):
            save_state(limited_xy=[int(x), int(y)])
            return
        if "消費" in t or "練習狩獵" in t:                # 開到別的場地 → 關掉,試下一個位置
            C.tap(*DLG_CLOSE); time.sleep(1.2)
    shot(screen(), "limited")
    raise RuntimeError("期間限定狩獵場的選券視窗打不開" if told or p or new else "地圖上找不到期間限定狩獵場")


def unknown_limited(img):
    """打開地圖時順便看有沒有沒預告到的期間限定狩獵場(2027-01-01:每次活動都要自己接得住)→ 記進 event_board.json,下一輪巡場就會去打。
    平常的地圖沒有「限定」兩個字;這個標籤的「期間」常讀成「期問」,只認「限定」。"""
    try:
        import event_board
        if event_board.running() or new_on_map(img) is None or not re.search("限定|期.{0,2}定", text_of(ocr(img, MAP_AREA))):
            return
        if line := event_board.found_open(A.account):
            shot(img, "limited_new")
            log(line)
            history(line)
    except Exception as e:                  # noqa: BLE001  不影響這場狩獵
        log(f"看地圖上的期間限定狩獵場失敗:{str(e)[:80]}")


def open_ticket_dialog(btn):
    """小屋 → 養殖中心 → 進貨小豬 → 小豬狩獵 → 場地 → 選券視窗。回傳 (券數 dict, 畫面) 或 raise。"""
    # 2026-12-21:買完券關商店後直接點 BTN_STOCK 曾點進「拍賣」(畫面還在切換)→ OCR 找「進貨小豬」再點,不對就關掉重試一次
    for attempt in range(2):
        C.tap(*TAB_BREED); time.sleep(2)
        img = screen()
        p = find_text(ocr(img, (100, 280, 800, 460)), "進貨小豬")
        C.tap(*(p or BTN_STOCK)); time.sleep(2)
        img = screen()
        if "小豬狩獵" in text_of(ocr(img, (100, 980, 800, 1120))):
            break
        shot(img, "nav1")
        if attempt:
            raise RuntimeError("進貨小豬畫面沒看到「小豬狩獵」")
        log("進貨小豬畫面不對(可能點到別的面板)→ 回小屋重試")
        back_pen()
    C.tap(*BTN_HUNT); time.sleep(2)
    img = screen()
    t = text_of(ocr(img, (60, 1300, 900, 1440)))
    if "NORMAL" not in t:
        shot(img, "nav2")
        raise RuntimeError("沒進到小豬狩獵地圖")
    tickets = {k: badge_count(img, cx) for k, cx in BADGE_CX.items()}
    unknown_limited(img)
    if A.field == event_pigs.LIMITED:
        open_limited(img)
        return tickets, screen()
    if A.field in GLOBAL_ORDER:
        open_global_region(A.field)
    else:
        C.tap(*FIELD_POS[A.field]); time.sleep(1.5)
    img = screen()
    t = text_of(ocr(img, (150, 540, 750, 920)))
    want = GLOBAL_OCR[A.field] if A.field in GLOBAL_ORDER else (("活動狩",) if A.field == "活動狩獵" else (A.field + "狩獵",))
    if not any(w in t for w in want) or "一次會消費" not in t:
        shot(img, "nav3")
        raise RuntimeError(f"沒看到{A.field}狩獵的選券視窗:{t[:80]}")
    return tickets, img


def ticket_at(img, kind):
    """選券視窗裡那張券的位置。期間限定的視窗沒看過,說明長短不同券會上下移 → 用券的圖找;找不到用平常的位置。"""
    p = btn(img[500:1250], "ticket_event") if A.field == event_pigs.LIMITED else None
    return (p[0], p[1] + 500) if p else TICKET_POS[kind]


# 道具設備 → 狩獵 分頁 → 狩獵券(NORMAL)(2026-12-15 BLUE 實測;按「購買」直接扣 500pt,沒有確認視窗)
BTN_SHOP, SHOP_HUNT_TAB, SHOP_NORMAL = (450, 705), (535, 470), (280, 715)
SHOP_ITEM_X = (740, 575)                       # 購買視窗右上的 X
SHOP_SPECIAL = (618, 715)                     # 2026-12-25 實看:狩獵分頁右上格
SHOP_BUY, SHOP_OK, SHOP_CLOSE = (590, 1188), (450, 1005), (745, 340)
NORMAL_PRICE = 500
PRICE = {"NORMAL": NORMAL_PRICE, "SPECIAL": 10000}


def buy_ticket(kind="NORMAL", check=False):
    """用遊戲 pt 買 1 張狩獵券。NORMAL 500pt(使用者 2026-12-15 同意,不限次數);SPECIAL 10000pt(2026-12-25 同意,
    每週上限 hunt_daily.SPECIAL_WEEKLY_BUY)。只在每一步畫面都對時才按,「點數儲值」(真錢)那顆鈕永遠不碰。
    check=True:核對購買視窗後關掉,不買。回傳 True = 買到(check:視窗內容正確)。之後停在養殖中心選單(呼叫端再開狩獵地圖)。"""
    C.tap(*TAB_BREED); time.sleep(1.5)
    img = screen()
    if "道具設備" not in text_of(ocr(img, (60, 620, 840, 790))):
        shot(img, "shop1")
        raise RuntimeError("養殖中心沒看到「道具設備」")
    C.tap(*BTN_SHOP); time.sleep(1.8)
    C.tap(*SHOP_HUNT_TAB); time.sleep(1.5)
    img = screen()
    t = text_of(ocr(img, (100, 560, 800, 860)))
    if "狩獵券" not in t:
        shot(img, "shop2")
        raise RuntimeError(f"道具設備的狩獵分頁沒看到狩獵券:{t[:60]}")
    C.tap(*(SHOP_SPECIAL if kind == "SPECIAL" else SHOP_NORMAL)); time.sleep(1.5)
    img = screen()
    t = text_of(ocr(img, (150, 600, 760, 1250)))
    # 「購買」鈕字 OCR 常讀不到 → 只認 NORMAL + 500pt + 擁有N個(稀有券視窗是 SPECIAL / 10000pt)
    tt = t.replace(" ", "")
    m = re.search(r"擁有(\d+)個", tt)
    good = (re.search(rf"(?<!\d){PRICE[kind]}pt", tt) and "擁有" in tt
            and (("NORMAL" in tt and "稀有" not in tt) if kind == "NORMAL" else ("稀有狩獵券" in tt and "NORMAL" not in tt)))
    if check:
        log(f"購買視窗 {kind}:{'OK' if good else '不對'} {tt[:80]}")
        C.tap(*SHOP_ITEM_X); time.sleep(1)
        C.tap(*SHOP_CLOSE); time.sleep(1)
        return bool(good)
    if not good:
        shot(img, "shop3")
        C.tap(*SHOP_CLOSE); time.sleep(1)
        raise RuntimeError(f"狩獵券購買視窗內容不對,沒按購買:{t[:80]}")
    before = int(m.group(1)) if m else None
    if kind == "SPECIAL":
        import hunt_daily
        if A.account != "blue" or before != 0 or not hunt_daily.special_can_buy("blue", 10 ** 9)[0]:   # 點數由 hourly 先算過
            C.tap(*SHOP_ITEM_X); time.sleep(1)
            C.tap(*SHOP_CLOSE); time.sleep(1)
            log(f"稀有券不買:擁有 {before} 張,這週已買 {hunt_daily.special_bought('blue')} 張")
            return False
        hunt_daily.note_special_buy("blue")             # 按之前先記,當掉也不會多買
    C.tap(*SHOP_BUY); time.sleep(1.5)
    img = screen()
    t = text_of(ocr(img, (150, 740, 760, 1080)))
    ok = "購買了" in t
    if not ok:
        shot(img, "shop4")
    p = btn(img, "btn_ok") or (find_text(ocr(img), "OK") if ok else None) or SHOP_OK
    C.tap(*p); time.sleep(1.2)
    C.tap(*SHOP_CLOSE); time.sleep(1.2)
    log(f"買 {kind} 狩獵券 ×1:{'OK' if ok else '沒看到「購買了」'}(原本 {before} 張)")
    if ok:
        print(f"BOUGHT={PRICE[kind]}pt", flush=True)
    elif kind == "SPECIAL":
        hunt_daily.note_special_buy("blue", ok=False)
    return ok


def save_state(**kw):
    """hunt_state_<帳號>.json:最後讀到的券數、留下的豬(時間)。hunt_daily.py 用來決定要不要跑。"""
    import hunt_daily
    path = os.path.join(HERE, f"hunt_state_{A.account}.json")
    try:
        st = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if "tickets" in kw:
        st["tickets"], st["tickets_at"] = kw["tickets"], time.strftime("%Y-%m-%d %H:%M")
    if kw.get("items"):
        st["items"], st["items_at"] = kw["items"], time.strftime("%Y-%m-%d %H:%M")
    if "mushroom_fail" in kw:                 # 連續沒生效次數;2 次就不再用(hunt_daily.options),修好後改回 0
        st["mushroom_fail"] = 0 if kw["mushroom_fail"] == 0 else st.get("mushroom_fail", 0) + 1
    if "apple_fail" in kw:                    # 用了蘋果卻抓到另一個性別;2 次就不再用(hunt_daily.options)
        st["apple_fail"] = st.get("apple_fail", 0) + 1
    if "limited_xy" in kw:
        st["limited_xy"] = kw["limited_xy"]
    if "aids" in kw:                          # 蝸牛/大套索的試用結果 {名稱: ok/bad};bad 要重試就刪掉
        st["aids"] = kw["aids"]
    if kw.get("kept"):
        st.setdefault("kept", []).append(dict(time=time.strftime("%Y-%m-%d %H:%M"), **kw["kept"]))
        st["kept"] = st["kept"][-50:]
    hunt_daily.save_json(path, st)


def history(line):
    with open(HIST, "a", encoding="utf-8") as f:
        f.write(f"- {time.strftime('%Y-%m-%d %H:%M')} (狩獵){line}\n")


def hunt(plan):
    tbtn = plan["ticket_btn"]
    img = screen()
    if not ("飼養頭數" in text_of(ocr(img, (0, 1150, 900, 1320)))):
        if not go_pen():
            shot(screen(), "start")
            raise RuntimeError("開始時不在豬豬小屋,也回不去")
        img = screen()
    pc = pen_count(img)
    log(f"小屋 {pc}")
    if pc and pc[0] >= pc[1] and not A.dry:
        return 3, f"{A.field}{A.ticket}券:小屋 {pc[0]}/{pc[1]} 已滿,沒狩獵", None
    may_buy = {"NORMAL": A.buy_normal, "SPECIAL": A.buy_special}.get(tbtn)
    bought = False
    if may_buy and not A.dry and (hunt_state().get("tickets") or {}).get(tbtn) == 0:
        bought = buy_ticket(tbtn)                       # 2026-12-29:上次就用完了 → 先買,不用走到選券才發現(少走一趟,約 20 秒)
        back_pen()
    tickets, img = open_ticket_dialog(tbtn)
    log(f"券:{tickets}")
    save_state(tickets=tickets)
    if A.dry:
        back_pen()
        return 0, None, f"dry:小屋 {pc} 券 {tickets}"
    while True:
        n_t = tickets.get(tbtn)
        need_buy = n_t == 0
        if not need_buy:
            C.tap(*ticket_at(img, tbtn)); time.sleep(2)
            img = screen(); t = text_of(ocr(img, (100, 450, 800, 1200)))     # 只看視窗區(上方 pt 列不算)
            if "小屋已滿" in t:
                C.tap(*(btn(img, "btn_ok") or (450, 895))); time.sleep(1.2)
                back_pen()
                return 3, f"{A.field}{A.ticket}券:小屋已滿,沒狩獵", None
            if any(w in t for w in ("購買", "pt", "儲值", "不足")):   # 沒券時可能跳買券視窗:這個視窗絕不按「好」
                shot(img, "buy_prompt")
                C.tap(*(btn(img, "btn_no", "btn_x") or DLG_CLOSE)); time.sleep(1.2)
                need_buy = True
        if not need_buy:
            break                                       # 已經開始(使用道具/狩獵畫面)
        back_pen()
        # 2026-12-15:普通券用完 → 到「道具設備」用 pt 買 1 張(只有 --buy-normal、只買一次)
        # 2026-12-25:稀有券同樣做法(--buy-special);活動券不能買
        if bought or not may_buy:
            save_state(tickets=dict(tickets, **{tbtn: 0}))      # 徽章讀不到但遊戲說沒券 → 記 0,下一格才不會再選
            return 4, f"{A.field}{A.ticket}券:沒有 {tbtn} 券,沒狩獵" + ("(買了但還是沒券)" if bought else ""), None
        if not buy_ticket(tbtn):
            back_pen()
            return 4, f"{A.field}{A.ticket}券:沒有 {tbtn} 券,用 pt 買失敗,沒狩獵", None
        bought = True
        back_pen()                                      # 2026-12-21:從小屋重新走,免得商店還在關
        tickets, img = open_ticket_dialog(tbtn)
        log(f"買券後:{tickets}")
        save_state(tickets=tickets)
        if tickets.get(tbtn) is None:
            tickets[tbtn] = 1                           # 徽章讀不到 → 剛買的那張當作有
    # 2026-12-22:券已經用掉 → 馬上扣掉存檔。以前只在開選券視窗時存「用之前」的張數,用掉最後一張稀有券後
    # 下一輪還以為有 1 張 → 空跑(12-16、12-20、12-21、12-22 共 4 次)。下次開視窗會重讀真正的張數。
    if isinstance(tickets.get(tbtn), int):
        save_state(tickets=dict(tickets, **{tbtn: max(0, tickets[tbtn] - 1)}))
    before_nos = pig_nos()
    force = [x.strip() for x in A.force.split(",") if x.strip()]
    aim = ColorAim(plan)
    caught, released, throws, misses = [], [], 0, 0
    kept = None
    items, mush, mush_checked, aids_used = None, False, False, []
    mush_tapped, apple = False, None
    result_note = None
    t_end = time.time() + A.max_min * 60
    unknown = 0
    rec = {}
    try:
        while time.time() < t_end:
            touch_lock()
            t_img = time.time()
            img = screen()
            if aim.vis.in_game(img):
                unknown = 0
                aim.refresh()
                if not aim.stream:
                    time.sleep(0.3); continue
                # 場上應該全是這個顏色;有沒有生效以這裡為準(道具畫面判斷「沒選取」也照樣核對,2026-12-26)
                if mush_tapped and throws == 0 and not mush_checked and any(aim.colors):
                    mush_checked = True
                    good = {c for c in aim.colors if c} == {A.mushroom}
                    log(f"{A.mushroom}蘑菇{'生效' if good else '沒生效'}:場上 {aim.colors}")
                    save_state(mushroom_fail=0 if good else 1)
                    if good and not mush:
                        mush = True
                        if (items or {}).get(A.mushroom, 0) > 0:
                            items[A.mushroom] -= 1
                            save_state(items=dict(hunt_state().get("items") or {}, **items))
                cmd = force[throws] if throws < len(force) else "auto"
                aim.low = cmd == "release"
                rec = aim.throw_miss(img, t_img) if cmd == "miss" else aim.throw(img, t_img, chances_left(img) or max(1, hunt_plan.ROPES - throws))
                if rec is None:
                    continue
                rec["cmd"] = cmd
                throws += 1
                log(f"第 {throws} 繩:瞄 {rec.get('color')}(場上 {aim.colors});" + " > ".join(
                    f"{c} {v:.2f}" for c, v in sorted(aim.gain.items(), key=lambda x: -x[1])))
                time.sleep(1.5)
                if after_throw(aim):
                    log(f"第 {throws} 繩沒套到(瞄 {', '.join('%.0f' % v for v in rec.get('aim') or ())})")
                continue
            boxes = ocr(img)
            t = text_of(boxes)
            if "飼養頭數" in t and "放牧場" in t:
                break                                   # 已經回到小屋(進貨後遊戲自己跳回?)
            if "成功" in t and ("體重" in t or "筆記" in t):
                time.sleep(1.5)                         # 星星和右上角的標籤是動畫,剛跳出時還沒畫好
                img = settled(screen()); boxes = ocr(img); t = text_of(boxes)
                res = read_result(img, boxes)
                p_shot = shot(img, "caught")
                forced_release = bool(rec) and rec.get("cmd") == "release"
                aimed = rec.get("color") if rec else None; rec = {}
                color = caught_color = pig_color(img) or aimed
                if aimed and color != aimed:
                    log(f"瞄 {aimed},套到的是 {color}")
                left = res["chances_left"] if res["chances_left"] is not None else max(0, hunt_plan.ROPES - throws)
                if apple and res["sex"] not in (apple, None):
                    log(f"{A.apple}沒生效:抓到 {res['sex']}")
                    save_state(apple_fail=1)
                    plan["sex"] = apple = None
                last, rest = left == 0, list(aim.colors)
                if color in rest:
                    rest.remove(color)
                badge = "當月" in t if plan.get("event") and not plan["year"] else None      # 右上角的「當月限定豬種獲得!!」
                keep, p_new, m, w, again = hunt_plan.judge(plan, color, res["rare"], res["picky"], res["exer"], res["sex"], rest, left, badge)
                why = f"{color} ★{res['rare']} {res['picky']} 放牧{res['exer']} {res['sex']}{' 當月限定' if badge else ''} → 新圖鑑機率 {p_new:.0%}(候選 {'、'.join('#%d%s' % (c['pNo'], c['name']) for c in m[:6])})"
                why += f";值 {w:.2f}," + ("最後一次" if last else f"放生再抓平均 {again:.2f}(還有 {left} 繩)")
                if forced_release and not last:
                    if p_new == 0:
                        keep = False; why += ";測試:放生(確定不是新圖鑑)"
                    else:
                        why += ";測試要放生,但可能是新圖鑑 → 不放生"
                log(("留:" if keep else "放生:") + why + f"  截圖 {p_shot}")
                caught.append(dict(res, color=caught_color, keep=keep, p_new=p_new, shot=p_shot))
                # 2026-12-15 實測:成功畫面問「要選這頭小豬嗎?」好 = 留(進貨)、不好 = 放生
                pos = btn(img, "btn_yes") if keep else btn(img, "btn_no")
                if not pos:
                    if "要選這頭" not in t:
                        raise RuntimeError(f"成功畫面找不到好/不好:{t[:120]}")
                    pos = YES_POS if keep else NO_POS
                C.tap(*pos); time.sleep(2)
                if keep:
                    kept = caught[-1]
                    # 進貨後可能還有確認/OK 視窗
                    for _ in range(4):
                        img2 = screen(); b2 = ocr(img2); t2 = text_of(b2)
                        p = btn(img2, "btn_ok", "btn_yes") or find_text(b2, "OK", "是")
                        if "成功" in t2 and "進貨" in t2:
                            continue
                        if p and "飼養頭數" not in t2:
                            C.tap(*p); time.sleep(1.5); continue
                        break
                    break
                else:
                    released.append(caught[-1])
                    for _ in range(3):                  # 放生確認視窗
                        img2 = screen(); b2 = ocr(img2); t2 = text_of(b2)
                        p = btn(img2, "btn_yes", "btn_ok") or find_text(b2, "是", "OK", "確定")
                        if p and not aim.vis.in_game(img2) and "放生" in t2:
                            C.tap(*p); time.sleep(1.5); continue
                        break
                continue
            if any(w in t for w in ("影片", "廣告", "觀看")):
                p = find_text(boxes, "關閉") or AD_CLOSE      # 「收看影片」在右邊,絕不點
                log(f"看影片 +1 次的視窗 → 關閉(不看):{t[:80]}")
                shot(img, "ad")
                C.tap(*p); time.sleep(2)
                continue
            if "失敗" in t or "沒抓到" in t or "逃走" in t:
                misses += 1
                log(f"沒抓到({misses}):{t[:80]}")
                p = btn(img, "btn_ok", "btn_yes") or find_text(boxes, "OK", "下一", "繼續")
                if p:
                    C.tap(*p)
                time.sleep(1.5)
                continue
            if any(w in t for w in ("結束", "用完")) and "開始" not in t:
                result_note = t[:100]
                p = btn(img, "btn_ok", "btn_yes") or find_text(boxes, "OK", "關閉")
                if p:
                    C.tap(*p); time.sleep(1.5)
                break
            if throws == 0 and btn(img, "btn_start"):       # 「使用道具」畫面:留一張圖(有哪些道具、各幾個)
                if items is None:                           # 只在第一次看到這個畫面時處理
                    shot(img, "items")
                    items = read_items(img) or {}
                    log(f"道具:{items or '讀不到'}")
                    want = A.mushroom and any(o["color"] == A.mushroom and o.get("uniq") for o in plan["colors"])
                    if want and items.get(A.mushroom, 1) > 0:
                        mush, mush_tapped = use_item(img, A.mushroom), True
                        if mush and items:
                            items[A.mushroom] -= 1
                        if mush:
                            st0 = hunt_state()
                            have = dict(st0.get("items") or {}, **items)     # 大套索個數不在這個畫面,用上次記的
                            aid_list = aids_to_use(st0, have)
                            if aid_list:
                                aids_used, bad = add_aids(img, A.mushroom, aid_list, have)
                                items = have
                                if bad:
                                    save_state(aids=dict(st0.get("aids") or {}, **{a: "bad" for a in bad}))
                    if A.apple and items.get(A.apple, 0) > 0 and use_item(img, A.apple):
                        items[A.apple] -= 1
                        plan["sex"] = apple = hunt_plan.APPLES[A.apple]
                    save_state(items=dict(hunt_state().get("items") or {}, **items))
                    if want or A.apple:
                        continue                            # 點過道具 → 重新看畫面再按「開始」
            p = btn(img, "btn_start", "btn_yes", "btn_ok") or find_text(boxes, "開始", "OK")
            if p:
                C.tap(*p); time.sleep(1.5); unknown = 0
                continue
            if "飼養頭數" in t or ("NORMAL" in t and "SPECIAL" in t) or \
                    any(w in t for w in ("小豬狩", "券交換", "練習場", "全球狩")):
                break                                   # 回到小屋 / 小豬狩獵地圖(地圖上 NORMAL 字樣 OCR 常讀不到)
            x = btn(img, "btn_x", th=0.85)
            if x and "排名" in t:                        # 結束後的連續捕獲排名面板
                C.tap(*x); time.sleep(1.2); continue
            unknown += 1
            if unknown in (1, 5):
                log(f"認不得的畫面({unknown}):{t[:150]}  截圖 {shot(img, 'unknown')}")
            if unknown >= 8:
                raise RuntimeError("狩獵中畫面一直認不得")
            time.sleep(1)
    finally:
        aim.close()
    back_pen()
    np_ = newest_pig(before_nos) if kept else None      # 2026-12-29:以前在狩獵畫面就讀,106 次有 104 次等滿 40 秒還是沒有
    if np_:
        kept["no"], kept["bType"], kept["name"] = np_
        with open(OBS, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(time=time.strftime("%Y-%m-%d %H:%M"), account=A.account, field=A.field, ticket=A.ticket, color=kept["color"],
                                    rare=kept["rare"], picky=kept["picky"], exer=kept["exer"], sex=kept["sex"], bType=np_[1], name=np_[2]), ensure_ascii=False) + "\n")
    if aids_used:
        new_aids = judge_aids(aids_used, hunt_state().get("aids"), throws, len(caught))
        log(f"輔助道具 {'、'.join(aids_used)}:丟 {throws} 繩抓到 {len(caught)} → {new_aids}")
        save_state(aids=new_aids)
    parts = []
    if kept:
        save_state(kept=dict(field=A.field, ticket=A.ticket, bType=kept.get("bType"), name=kept.get("name"),
                             color=kept.get("color"), rare=kept.get("rare"), **({"no": kept["no"]} if kept.get("no") else {})))
        nm = f"#{kept.get('bType')} {kept.get('name')}" if kept.get("bType") else f"{kept['color']}豬"
        have = plan["have"] if plan.get("event") else hunt_plan.collected(A.account)[0]
        new = kept.get("bType") and kept["bType"] not in have
        parts.append(f"留 {nm}★{kept['rare']}" + (("(沒收過的活動豬)" if plan.get("event") else "(新圖鑑)") if new else "")
                     + ("(集章活動要的)" if str(kept.get("bType")) in A.want.split(",") else ""))
    if released:
        parts.append("放生 " + "、".join(f"{r['color']}★{r['rare']}{r['picky'] or ''}" for r in released))
    if not kept and not released:
        parts.append("沒抓到")
    left = (n_t - 1) if isinstance(n_t, int) else "?"
    line = (f"{A.field}{A.ticket}券:" + (f"買 {tbtn} 券 ×1(-{PRICE[tbtn]}pt);" if bought else "")
            + ("用" + "+".join([f"{A.mushroom}蘑菇"] * mush + aids_used + [A.apple] * bool(apple)) + ";" if mush or apple else "") + ";".join(parts)
            + f";丟 {throws} 繩;剩 {tbtn} {left} 張")
    return 0, line, None


def main():
    return _main()


def _main():
    os.chdir(HERE)
    os.makedirs(SHOTS, exist_ok=True)
    C.adb("connect", C.DEVICE)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    plan = None
    if A.wait_slot:
        end = time.time() + A.wait_slot * 60
        while True:
            pc = None
            if lock_owner() is None:
                img = C.screen()
                if img is not None and "飼養頭數" in text_of(ocr(img, (0, 1150, 900, 1320))):
                    pc = pen_count(img)
            if pc and pc[0] < pc[1]:
                log(f"小屋有空位 {pc}")
                break
            if time.time() > end:
                log(f"等了 {A.wait_slot:g} 分鐘小屋都沒空位(最後讀到 {pc}),這次不狩獵")
                return 3
            time.sleep(60)
    if not A.in_lock and not take_lock():
        return 1
    try:
        if A.buy_check:                     # 2026-12-25:只核對購買視窗,不買、不狩獵
            ok = buy_ticket(A.buy_check, check=True)
            back_pen()
            print(f"CHECK={A.buy_check} {'OK' if ok else 'NG'}")
            return 0 if ok else 2
        import mumu_poop
        owned = []
        try:
            import mumu_pig_state as PS
            p = mumu_poop.ensure_root()
            rs = PS.rows(p, mumu_poop.heap_regions(p))
            owned = sorted({int(r["bType"]) for r in rs.values() if r.get("isAlive") in ("1", None)})
            try:                            # 2026-12-22:補之前狩獵留下、當時讀不到品種的紀錄
                import hunt_daily
                for t, no, nm in hunt_daily.backfill(A.account, rs):
                    log(f"補讀品種:{t} 留下的是 no{no} {nm}")
            except Exception as e:          # noqa: BLE001
                log(f"補讀品種失敗:{e}")
        except Exception as e:              # noqa: BLE001
            log(f"讀小屋品種失敗(計畫不扣掉在養的):{e}")
        if A.field in (event_pigs.FIELD, event_pigs.LIMITED):      # 活動豬不算圖鑑登錄數 → 顏色和留/放生照 event_pigs.py
            import event_board
            lim = event_board.limited()
            year = (lim[2] if lim else time.localtime().tm_year - 1) if A.field == event_pigs.LIMITED else None
            left = (lim[1] - datetime.datetime.now()).total_seconds() / 3600 if lim and year else None
            plan = event_pigs.plan(A.account, owned, year, left=left, tickets=(hunt_state().get("tickets") or {}).get("EVENT"))
        else:
            plan = hunt_plan.build(A.account, A.field, A.ticket, owned, not A.no_last_keep, [int(x) for x in A.want.split(",") if x])
        json.dump(plan, open(os.path.join(HERE, f"hunt_plan_{A.account}.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        log(f"{NAME} {A.field}{A.ticket}券 開始;顏色順序 " + " > ".join(
            f"{o['color']}({o['new']}/{o['n']})" for o in plan["colors"]))
        for line in hunt_plan.describe(plan)[2:]:          # 2026-12-16:每次記下這次的留/放生條件
            log("  規則 " + line)
        code, line, note = hunt(plan)
        if line and not A.dry:
            history(line)
        log(f"結束(代碼 {code}):{line or note}")
        print(f"RESULT={code} {line or note}")
        return code
    except Exception as e:                  # noqa: BLE001
        p = shot(C.screen(), "error")
        log(("狩獵失敗 " if A.in_lock else "需要AI:狩獵出錯 ") + f"{e}(截圖 {p})")
        ok = False
        try:
            ok = go_pen()
        except Exception:                   # noqa: BLE001
            pass
        history(f"{A.field}{A.ticket}券:狩獵失敗:{str(e)[:80]}" + ("" if ok else ";回不到豬豬小屋"))
        print(f"RESULT=2 {e}")
        if not ok:
            print("PEN=LOST")                   # hourly.py 看到這行才叫醒 AI(其他失敗照常進貨)
        return 2
    finally:
        if not A.in_lock:
            drop_lock()


if __name__ == "__main__":
    sys.exit(main())

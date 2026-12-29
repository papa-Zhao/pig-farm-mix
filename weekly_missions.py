"""每週任務:讀任務頁、存進度、領獎勵(2026-12-14 從 hourly.py 的自動巡場拆出來)。
用法(遊戲資料夾;賺錢號前面加 money):
    python weekly_missions.py [money]            開任務頁 → 讀每個任務(名稱/進度/獎勵/截止)→ 亮著的「獲得」全點掉
                                                 → 再讀一次 → 存 weekly_blue.json / weekly_money.json → 回小屋
    python weekly_missions.py [money] --dry      只讀不領
    python weekly_missions.py [money] --no-wake  日報開始時跑(2026-12-22 起):同第一行,失敗不另外叫醒 AI
    python weekly_missions.py [money] --learn-reward 名稱 [序號]   把目前畫面第 N 列(預設 0=第一個週任務)的獎勵圖存成樣板
排程(工作排程器,不經 hourly.py):每週一 08:00(BLUE)/ 08:10(賺錢號)更新任務;每天 21:00 再跑一次,
把當天做完的任務領掉並更新進度;日報(每天約 08:15)開始時也會跑一次。巡場(hourly.py --auto)不再碰任務。
運作:建 lock(清便便/巡場會跳過)→ 打開任務 → 用 Windows OCR(ocr_boxes.ps1)讀名稱和進度 →
      獎勵圖用 templates\\mission_reward\\<獎勵名>.png 樣板認,認不得 → 存成 unknown_*.png 並寫「未知獎勵」。
結束代碼:0 = 完成;1 = 需要AI(印「需要AI:」並呼叫 wake_ai.py)。
"""
import argparse, hashlib, json, os, re, subprocess, sys, time

# pythonw 沒有主控台,直接叫 adb 會每次閃一個黑視窗:讓所有子程序預設不開視窗(2026-12-14)
_popen_init = subprocess.Popen.__init__
def _no_window_init(self, *a, **k):
    k["creationflags"] = k.get("creationflags", 0) | 0x08000000
    _popen_init(self, *a, **k)
subprocess.Popen.__init__ = _no_window_init

ap = argparse.ArgumentParser()
ap.add_argument("who", nargs="?", default="blue")
ap.add_argument("--dry", action="store_true")
ap.add_argument("--learn-reward", nargs="+")
ap.add_argument("--close", action="store_true")
ap.add_argument("--no-wake", action="store_true", help="失敗只印需要AI,不叫醒 CLI(日報自己跑時用)")
a = ap.parse_args()
MONEY = a.who.lower() == "money"
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
if sys.stdout is None or os.environ.get("WEEKLY_LOG"):         # 排程用 pythonw 跑 → 輸出寫 logs\weekly_*.log
    os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs"), exist_ok=True)
    sys.stdout = sys.stderr = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs",
                                                "weekly_money.log" if MONEY else "weekly_blue.log"), "a", encoding="utf-8", buffering=1)
    print("===== " + time.strftime("%Y-%m-%d %H:%M:%S") + " 週任務")
else:
    sys.stdout.reconfigure(encoding="utf-8")

import cv2                              # noqa: E402
import numpy as np                      # noqa: E402
import clean as C                       # noqa: E402
import gamelock                         # noqa: E402

HERE = C.HERE
PY = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python312", "python.exe")    # 排程用 pythonw 跑,子程序要 python.exe
NAME = "賺錢號" if MONEY else "BLUE"
STATE = os.path.join(HERE, "weekly_money.json" if MONEY else "weekly_blue.json")
HIST = os.path.join(HERE, "money_history.md" if MONEY else "farm_history.md")
LOCK = os.path.join(HERE, "busy_money.lock" if MONEY else "busy.lock")
LOCK_TEXT = "週任務(自動)"               # (自動):rank_info / daily_prep / hourly 會等它,不當成另一個 AI
CAP = os.path.join(HERE, "captures")
SHOT = os.path.join(CAP, "weekly_money.png" if MONEY else "weekly_ai.png")
RW_DIR = os.path.join(C.TPL, "mission_reward")
OPEN, CLOSE_X = (690, 80), (745, 367)
PANEL_Y = (555, 1285)                   # 任務面板內容區(900x1600)
ROW_H = 175                             # 名稱列 y → 這一列最下面(進度/獲得鈕)的距離
SECTIONS = ("每週任務", "每日任務", "活動", "限時任務")
TMP = os.path.join(os.environ.get("TEMP", HERE), f"weekly_ocr_{'m' if MONEY else 'b'}.png")


# ---------- 小工具 ----------
def despace(s):
    return re.sub(r"\s+", "", s)


def ocr(img, quiet=False):
    """回傳 [(x, y, w, h, 文字(已去空白), 原文)]。"""
    C.imwrite(TMP, img)
    for attempt in range(2):            # 2026-12-15:PowerShell/OCR 偶爾失敗 → 等 1 秒重讀一次
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "ocr_boxes.ps1"), "-img", TMP],
                           capture_output=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:           # 空白小圖本來就沒字,不重讀(read_qty 一次讀 9 張)
            break
        time.sleep(1)
    if r.returncode:                    # 代碼 0 沒輸出 = 這塊沒有字(空白小圖),不算錯,不印
        print(f"(OCR 失敗:代碼 {r.returncode} {r.stderr.decode('utf-8', 'ignore')[-300:]})")
    out = []
    for line in r.stdout.decode("utf-8-sig", "ignore").replace("\r", "").splitlines():
        m = re.match(r"(-?\d+),(-?\d+),(\d+),(\d+)\t(.*)$", line)
        if m:
            x, y, w, h = map(int, m.groups()[:4])
            out.append((x, y, w, h, despace(m.group(5)), m.group(5)))
    return out


def ocr_crop(img, x0, y0, x1, y1, scale=2):
    c = img[max(0, y0):y1, max(0, x0):x1]
    c = cv2.resize(c, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    c = cv2.copyMakeBorder(c, 20, 20, 20, 20, cv2.BORDER_REPLICATE)
    return ocr(c)


def lit_buttons(img, tpl):
    """所有和樣板一樣(含顏色:灰掉的不算)的獲得鈕中心。"""
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    out = []
    h, w = tpl.shape[:2]
    tmean = tpl.reshape(-1, 3).mean(0)
    while True:
        _, v, _, loc = cv2.minMaxLoc(res)
        if v < 0.9:
            break
        x, y = loc
        patch = img[y:y + h, x:x + w].reshape(-1, 3).mean(0)
        if abs(patch - tmean).max() < 20:
            out.append((x + w // 2, y + h // 2))
        res[max(0, y - h):y + h, max(0, x - w):x + w] = -1
    return out


def stable_screen():
    """捲動還在滑的畫面會糊掉(OCR 會漏字)→ 連拍到兩張幾乎一樣才用。"""
    prev = C.screen()
    for _ in range(6):
        time.sleep(0.7)
        cur = C.screen()
        if prev is not None and cur is not None and float(np.abs(cur.astype(int) - prev.astype(int)).mean()) < 0.8:
            return cur
        prev = cur
    return prev

def swipe_up():
    C.adb("shell", "input", "swipe", "450", "1100", "450", "880", "700")
    time.sleep(1.8)


def swipe_down():
    C.adb("shell", "input", "swipe", "450", "880", "450", "1100", "400")
    time.sleep(1.2)


def panel_open(img):
    return img is not None and any("完成任務即可獲得道具" in t[4] or "任務" == t[4] for t in ocr(img[300:600]))


def close():
    C.tap(*CLOSE_X)
    time.sleep(1.5)
    C.tap(335, 205)                     # 豬豬小屋分頁
    time.sleep(2)


# ---------- 讀任務頁 ----------
def reward_templates():
    out = {}
    if os.path.isdir(RW_DIR):
        for f in os.listdir(RW_DIR):
            if f.endswith(".png") and not f.startswith("unknown_"):
                out[f[:-4]] = C.imread(os.path.join(RW_DIR, f))
    return out


def icon_crop(img, name_y):
    top = name_y - 12                   # 獎勵圖外框上緣
    tpl = img[top + 55:top + 135, 140:280]
    area = img[top + 35:top + 155, 125:295]
    return tpl, area


def reward_name(img, name_y, tpls):
    tpl, area = icon_crop(img, name_y)
    best, who = 0.0, None
    for n, t in tpls.items():
        if area.shape[0] < t.shape[0] or area.shape[1] < t.shape[1]:
            continue
        v = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))[1]
        if v > best:
            best, who = v, n
    if who and best >= 0.8:
        return who
    key = "unknown_" + hashlib.md5(tpl.tobytes()).hexdigest()[:8] + ".png"
    os.makedirs(RW_DIR, exist_ok=True)
    C.imwrite(os.path.join(RW_DIR, key), tpl)
    return f"未知獎勵({key})"


def cleared(img, name_y):
    """領過的列右邊會蓋一個橘色「CLEAR」豬頭章(獲得鈕消失)。數橘色像素。"""
    hsv = cv2.cvtColor(img[name_y + 10:name_y + 190, 585:775], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (4, 110, 150), (22, 255, 255))
    return int(m.sum() // 255) > 1500


def read_qty(img, name_y):
    """獎勵圖右下角的「xN」(棕色小字,白底)。Windows OCR 對單獨兩個字很不穩 → 換 6 種倍率/門檻/邊界各讀一次,取最多票。"""
    g = cv2.cvtColor(img[name_y + 135:name_y + 186, 225:310], cv2.COLOR_BGR2GRAY)
    votes = []
    for sc, th, pad in ((8, 0, (40, 200)), (8, 140, (40, 200)), (6, 0, (100, 300)), (6, 140, (100, 300)),
                        (8, 0, (100, 300)), (6, 0, (40, 200)), (10, 140, (40, 200)), (10, 0, (40, 200)), (7, 140, (60, 250))):
        b = cv2.resize(g, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
        b = cv2.copyMakeBorder(b, pad[0], pad[0], pad[1], pad[1], cv2.BORDER_CONSTANT, value=255)
        if th:
            _, b = cv2.threshold(b, th, 255, cv2.THRESH_BINARY)
        txt = "".join(t[4] for t in ocr(cv2.cvtColor(b, cv2.COLOR_GRAY2BGR), quiet=True))
        m = re.search(r"[xX×]\s*(\d+)", txt)
        if m:
            votes.append(int(m.group(1)))
    return max(set(votes), key=votes.count) if votes else None

def read_progress(img, name_y):
    """「N/M隻」:放大倍率不同的 3 種各讀一次取最多票。回傳 (進度, 目標, 單位) 或 None。"""
    votes = []
    for sc in (2, 3, 4):
        prog = ocr_crop(img, 330, name_y + 40, 560, name_y + ROW_H + 10, scale=sc)
        txt = "".join(t[4] for t in sorted(prog, key=lambda z: z[1]))
        m = re.search(r"(\d+)/(\d+)(\D{0,2})", txt)
        if m:
            votes.append((int(m.group(1)), int(m.group(2)), m.group(3)))
    return max(set(votes), key=votes.count) if votes else None

def read_view(img, state):
    """一個畫面裡「完整看得到」的任務列。state['section'] 會帶到下一個畫面。回傳 [row dict]。"""
    lines = [l for l in ocr(img) if PANEL_Y[0] - 40 <= l[1] <= PANEL_Y[1] + 10]    # 整張圖一起讀(切小圖時橘色小標籤會漏)
    tags = sorted((y, t) for x, y, w, h, t, r in lines if t in SECTIONS and x < 260)
    dead = {}
    for x, y, w, h, t, r in lines:
        if "為止" in t:
            m = re.search(r"(\d{1,2})/(\d{1,2})(\d{2}):(\d{2})為止", t)
            d = re.search(r"剩下(\d+)天", t)
            if m:
                dead[y] = (int(m.group(1)), int(m.group(2)), f"{m.group(3)}:{m.group(4)}", int(d.group(1)) if d else None)
    names = []
    for x, y, w, h, t, r in sorted(lines, key=lambda z: z[1]):
        if not (322 <= x <= 352) or y < PANEL_Y[0] or "為止" in t or "/" in t or len(t) < 3:
            continue
        if names and y - names[-1][0] < 50 and y - names[-1][0] > 0:        # 名稱太長換行 → 接起來
            names[-1] = (names[-1][0], names[-1][1] + t)
            continue
        names.append((y, t))
    order = state.setdefault("order", [])
    for _, tt in tags:
        if tt not in order:
            order.append(tt)
    rows = []
    for y, t in names:
        above = [tt for ty, tt in tags if ty < y]
        if above:
            sec = above[-1]
        elif tags:                        # 畫面裡第一個標籤之前的列 = 前一個區段
            i = order.index(tags[0][1])
            sec = order[i - 1] if i > 0 else None
        else:
            sec = order[-1] if order else None
        rows.append(dict(section=sec, task=t, y=y, full=(y + ROW_H <= PANEL_Y[1] + 5)))
    for ty, tt in tags:
        for dy, dv in dead.items():
            if abs(dy - ty) < 40:
                state.setdefault("deadlines", {})[tt] = dv
    return rows


def scan(tpl_get, claim=False):
    """從頭到尾滑一遍任務頁,回傳 (rows, deadlines, 點了幾個, 獎勵視窗文字, 有沒有卡住)。"""
    tpls = reward_templates()
    tpl_ok = C.imread(os.path.join(C.TPL, "btn_ok.png"))
    state = {}
    seen, order = {}, []
    got, popups, stuck = 0, [], False
    prev = None
    for step in range(12):
        if step:
            swipe_up()
        img = stable_screen() if step else C.screen()
        if img is None:
            stuck = True
            break
        if prev is not None and float(np.abs(img[PANEL_Y[0]:PANEL_Y[1]].astype(int) - prev[PANEL_Y[0]:PANEL_Y[1]].astype(int)).mean()) < 1.5:
            break                         # 滑不動了 = 到底
        prev = img
        if claim:
            n, pop, stuck = claim_here(img, tpl_get, tpl_ok)
            got += n
            popups += pop
            if stuck:
                break
            if n:
                img = C.screen()
                prev = img
        rows = read_view(img, state)
        lit = lit_buttons(img, tpl_get)
        for r in rows:
            if not r["full"]:
                continue
            r["lit"] = any(r["y"] + 20 <= by <= r["y"] + ROW_H + 10 for _, by in lit)
            r["_img"] = img
            key = (r["section"], r["task"])
            if key not in seen:
                order.append(key)
            seen.setdefault(key, []).append(r)
    rows = []
    for key in order:
        obs = sorted(seen[key], key=lambda o: abs(o["y"] - 780))     # 最靠中間的先(邊緣的列 OCR 常缺字),多個畫面都看得到就輪流試
        r = dict(obs[0])
        r["progress"] = r["target"] = r["qty"] = None
        r["unit"] = ""
        n = re.search(r"(\d+)", r["task"])
        name_t = int(n.group(1)) if n and not r["task"].startswith("累積出貨點數") else None
        for o in obs[:3]:
            if r["progress"] is None:
                got_p = read_progress(o["_img"], o["y"])
                if got_p:
                    p, t = got_p[0], name_t or got_p[1]
                    if p > t and not o.get("lit") and not cleared(o["_img"], o["y"]):   # 2026-12-14:超過目標卻不能領也沒 CLEAR 章 = OCR 讀錯,換下一個畫面
                        continue
                    r["progress"], r["target"], r["unit"] = got_p
            if r["qty"] is None:
                r["qty"] = read_qty(o["_img"], o["y"])
        n = re.search(r"(\d+)", r["task"])
        if r["target"] and n and not r["task"].startswith("累積出貨點數") and int(n.group(1)) != r["target"]:
            r["target"] = int(n.group(1))                           # 名稱裡的目標數比較準(OCR 曾把 6/15 讀成 6/75)
        img, y = r["_img"], r["y"]
        if r["task"].startswith("累積出貨點數") and r["target"]:
            r["task"] = f"累積出貨點數達到{r['target']}pt"            # 名稱被章蓋住時 OCR 會缺字
        r["cleared"] = cleared(img, y)
        r["icon"] = icon_crop(img, y)[0]
        r["reward"] = reward_name(img, y, tpls)
        for k in ("_img", "y", "full"):
            r.pop(k, None)
        rows.append(r)
    return rows, state.get("deadlines", {}), got, popups, stuck


def claim_here(img, tpl, tpl_ok):
    """目前畫面把亮著的獲得都點掉;獎勵視窗用 OK 關並把視窗文字記下來。回傳 (點了幾個, 視窗文字[], 有沒有卡住)。"""
    got, pops = 0, []
    for _ in range(8):
        if img is None:
            return got, pops, True
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, tpl_ok, cv2.TM_CCOEFF_NORMED))
        if v >= 0.85:                    # 獎勵視窗
            try:
                C.imwrite(os.path.join(CAP, "weekly_reward_money.png" if MONEY else "weekly_reward_ai.png"), img)
                txt = " ".join(t[4] for t in ocr(img[500:1100]) if t[4] and t[4].upper() != "OK")
                pops.append(txt[:80])
            except Exception:             # noqa: BLE001
                pass
            C.tap(loc[0] + tpl_ok.shape[1] // 2, loc[1] + tpl_ok.shape[0] // 2)
            time.sleep(2)
            img = C.screen()
            continue
        btns = lit_buttons(img, tpl)
        if not btns:
            return got, pops, False
        C.adb("shell", "input", "tap", *map(str, btns[0]))
        got += 1
        time.sleep(2.5)
        img = C.screen()
    C.imwrite(SHOT, cv2.resize(C.screen(), (450, 800), interpolation=cv2.INTER_AREA))
    return got, pops, True


# ---------- 存檔 ----------
def deadline_str(d):
    if not d:
        return None
    mon, day, hm, left = d
    now = time.localtime()
    year = now.tm_year + (1 if mon < now.tm_mon - 6 else 0)
    return f"{year}-{mon:02d}-{day:02d} {hm}"


def status(r):
    if r["progress"] is None:
        return "讀不出"
    if r.get("cleared"):
        return "已領"
    if r["lit"]:
        return "可領"
    if r["progress"] >= r["target"]:
        return "完成待確認"              # 進度到了,但沒有獲得鈕也沒有 CLEAR 章
    return "進行中"

def fix_names(rows, dls, old):
    """2026-12-15:名稱太長換行時 OCR 會截斷或拆成兩列(「從小豬狩獵中獲取1」+「小豬狩獵」),
    目標數又是從名稱取的 → 讀成 11/1、None/None。同一週的任務名稱不會變 → 用上次存的完整名稱對回來:
    名稱是上次某任務的開頭/一部分 → 換成完整名稱、目標改回名稱裡的數字;
    同一個完整名稱已經有別列對到 → 這列是換行的碎片,丟掉。"""
    if not old.get("deadline") or old.get("deadline") != deadline_str(dls.get("每週任務")):
        return rows
    prev = {}
    for x in old.get("missions", []) + old.get("others", []):
        prev.setdefault(x.get("section"), []).append(x["task"])
    taken, out = set(), []
    for r in sorted(rows, key=lambda r: r["progress"] is None):     # 有讀到進度的先對,碎片(多半沒進度)後對
        names = prev.get(r["section"], [])
        full = r["task"] if r["task"] in names else next(
            (n for n in names if n.startswith(r["task"]) or r["task"].startswith(n) or r["task"] in n), None)
        if full and (r["section"], full) in taken and r["task"] != full:
            print(f"週任務名稱碎片「{r['task']}」= 「{full}」的換行,略過")
            continue
        if full and full != r["task"]:
            print(f"週任務名稱「{r['task']}」讀不完整 → 用上次的「{full}」")
            r["task"] = full
            n = re.search(r"(\d+)", full)
            if n and not full.startswith("累積出貨點數"):
                r["target"] = int(n.group(1))
        if full:
            taken.add((r["section"], full))
        out.append(r)
    for r in out:                       # 進度超過目標:領過的就當剛好達標;沒領也不能領 = 讀錯,交給「沿用上次」
        if r["progress"] is not None and r["target"] and r["progress"] > r["target"] \
                and not r["task"].startswith("累積出貨點數"):
            if r.get("cleared") or r.get("lit"):
                r["progress"] = r["target"]
            else:
                r["progress"] = None
    order = {id(r): i for i, r in enumerate(rows)}
    return sorted(out, key=lambda r: order[id(r)])


def build(rows, dls):
    out = dict(account=NAME, updated=time.strftime("%Y-%m-%d %H:%M"), missions=[], others=[])
    for r in rows:
        item = dict(task=r["task"], progress=r["progress"], target=r["target"], unit=r["unit"],
                    reward=r["reward"], qty=r["qty"], status=status(r), section=r["section"])
        if r["section"] == "每週任務":
            out["missions"].append(item)
        else:
            out["others"].append(item)
    wk = dls.get("每週任務")
    if wk:
        out["deadline"] = deadline_str(wk)
        out["days_left"] = wk[3]
    ev = next((v for k, v in dls.items() if k != "每週任務"), None)
    if ev:
        out["other_deadline"] = deadline_str(ev)
    return out


def wake(why):
    if a.no_wake:
        return
    subprocess.run([PY, "wake_ai.py"] + (["money"] if MONEY else []) + ["--why", why], cwd=HERE,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def history(line):
    with open(HIST, "a", encoding="utf-8") as f:
        f.write(f"- {time.strftime('%Y-%m-%d %H:%M')} (週任務){line}\n")


def wait_lock():
    """別的巡場正在用遊戲 → 等它(最多 15 分鐘)。回傳 True = lock 已經是自己的。"""
    for _ in range(90):
        if gamelock.take(LOCK, LOCK_TEXT) is None:
            return True
        time.sleep(10)
    return False


def main():
    os.chdir(HERE)
    os.makedirs(CAP, exist_ok=True)
    import game_guard
    if since := game_guard.store_pending("money" if MONEY else "blue"):      # 2026-12-29:停在強制更新畫面,進不去遊戲
        print(f"等使用者更新遊戲({since} 起),週任務這次不做")
        return 0
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    tpl_get_path = os.path.join(C.TPL, "btn_get.png")
    if not os.path.exists(tpl_get_path):
        print("需要AI:缺「獲得」樣板 templates\\btn_get.png(從版控還原:git restore templates/btn_get.png)")
        return 1
    tpl_get = C.imread(tpl_get_path)
    if a.close:
        close()
        print("已關閉任務視窗")
        return 0
    if a.learn_reward:
        name = a.learn_reward[0]
        idx = int(a.learn_reward[1]) if len(a.learn_reward) > 1 else 0
        C.tap(*OPEN)
        time.sleep(2.5)
        rows, _, _, _, _ = scan(tpl_get)
        wk = [r for r in rows if r["section"] == "每週任務"]
        if idx < len(wk):
            C.imwrite(os.path.join(RW_DIR, name + ".png"), wk[idx]["icon"])
            print(f"已存獎勵樣板 {name}(第 {idx} 個週任務:{wk[idx]['task']})")
        print("目前:" + " | ".join(f"{r['task']}→{r['reward']}" for r in wk))
        close()
        return 0
    if not wait_lock():
        print("需要AI:遊戲一直被占用(lock 15 分鐘沒放),週任務這次沒做")
        wake("週任務:遊戲一直被占用,沒做成")
        return 1
    try:
        tpl_ok = C.imread(os.path.join(C.TPL, "btn_ok.png"))
        img = None
        for attempt in range(3):               # 畫面暫時被別的視窗占著(出貨結果、豬資料…)→ 點 OK 關掉、等一下再試
            img = C.screen()
            if panel_open(img):                 # 任務頁已經開著(上次沒關)就不要再點,免得點到別的東西
                break
            if img is not None:
                _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, tpl_ok, cv2.TM_CCOEFF_NORMED))
                if v >= 0.85:                   # 只有 OK 的通知視窗
                    C.tap(loc[0] + tpl_ok.shape[1] // 2, loc[1] + tpl_ok.shape[0] // 2)
                    time.sleep(2)
                    img = C.screen()
            C.tap(*OPEN)
            time.sleep(2.5)
            img = C.screen()
            if panel_open(img):
                break
            time.sleep(20)
        if not panel_open(img):
            C.imwrite(SHOT, cv2.resize(img, (450, 800), interpolation=cv2.INTER_AREA)) if img is not None else None
            print(f"需要AI:點了任務沒看到任務頁 → 看 {SHOT}")
            wake("週任務:任務頁打不開(畫面可能有視窗)")
            return 1
        rows, dls, _, _, stuck = scan(tpl_get)
        if not any(r["section"] == "每週任務" for r in rows):
            C.imwrite(SHOT, cv2.resize(C.screen(), (450, 800), interpolation=cv2.INTER_AREA))
            print(f"需要AI:讀不到每週任務 → 看 {SHOT}")
            wake("週任務:任務頁讀不到每週任務")
            return 1
        before = {(r["section"], r["task"]): r for r in rows}
        claimed, popups = 0, []
        if not a.dry and any(r["lit"] for r in rows):
            swipe_down(); swipe_down(); swipe_down()                 # 回到最上面
            rows, dls2, claimed, popups, stuck = scan(tpl_get, claim=True)
            dls = dls2 or dls
            if stuck:
                print(f"需要AI:任務畫面有點不掉的視窗(領了 {claimed} 個)→ 看 {SHOT},處理後 weekly_missions.py --close")
                wake("週任務:任務畫面卡住(領獎視窗點不掉)")
                return 1
        old = {}
        try:
            old = json.load(open(STATE, encoding="utf-8"))
        except (OSError, ValueError):
            pass
        rows = fix_names(rows, dls, old)
        data = build(rows, dls)
        oldq = {(x.get("section"), x["task"]): x.get("qty") for x in (old.get("missions", []) + old.get("others", []))}
        for it in data["missions"] + data["others"]:                 # OCR 讀不到數量 → 沿用上次同一個任務的(週內不會變)
            if it["qty"] is None:
                it["qty"] = oldq.get((it["section"], it["task"]))
        if old.get("deadline") and old.get("deadline") == data.get("deadline"):   # 同一週:進度不會倒退,比上次少 = OCR 讀錯 → 沿用上次
            oldp = {(x.get("section"), x["task"]): x for x in (old.get("missions", []) + old.get("others", []))}
            for it in data["missions"] + data["others"]:
                o = oldp.get((it["section"], it["task"]))
                if o and o.get("progress") is not None and (it["progress"] is None or it["progress"] < o["progress"]):
                    print(f"進度 {it['task']} 讀到 {it['progress']},比上次 {o['progress']} 少 → 沿用上次")
                    it["progress"], it["target"] = o["progress"], it["target"] or o.get("target")
                    it["unit"] = it["unit"] or o.get("unit", "")
                    if it["status"] == "讀不出":
                        it["status"] = o.get("status", "進行中")
        for it in data["missions"] + data["others"]:                 # 領過的:狀態改成「已領」,留獎勵
            b = before.get((it["section"], it["task"]))
            if b and b["lit"] and not a.dry and claimed and it["status"] != "可領":
                it["status"] = "已領"
                it["claimed_at"] = data["updated"]
        data["claimed_log"] = (old.get("claimed_log") or [])[-19:]
        if claimed:
            data["claimed_log"].append(dict(time=data["updated"], n=claimed, text=" / ".join(popups)))
        if old.get("deadline") and data.get("deadline") and data["deadline"] != old["deadline"]:
            data["new_week"] = True                                     # 這次讀到新的一週
        close()
        wk0 = data["missions"]
        summary = ";".join(f"{m['task']} {m['progress']}/{m['target']}({m['status']})" for m in wk0)
        data["summary"] = summary
        json.dump(data, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        wk = data["missions"]
        summary = ";".join(f"{m['task']} {m['progress']}/{m['target']}({m['status']})" for m in wk)
        if not a.dry and (claimed or old.get("summary") != summary):          # 沒變就不寫(每天 21:00 會再跑一次)
            history(f"本週任務(至 {data.get('deadline')}):{summary}" + (f";領了 {claimed} 個獎勵" if claimed else ""))
        print(f"{NAME} 週任務(至 {data.get('deadline')},剩 {data.get('days_left')} 天):")
        for m in wk:
            print(f"  {m['task']} {m['progress']}/{m['target']}{m['unit']} → {m['reward']}×{m['qty']} [{m['status']}]")
        for m in data["others"]:
            print(f"  (其他:{m['section']}) {m['task']} {m['progress']}/{m['target']}{m['unit']} [{m['status']}]")
        if claimed:
            print(f"領了 {claimed} 個獎勵:" + " / ".join(popups))
        unread = [m["task"] for m in wk if m["status"] == "讀不出"]
        unknown = [m["reward"] for m in wk if str(m["reward"]).startswith("未知獎勵")]
        if unread or unknown:
            print("提醒:" + (f"進度讀不出 {unread};" if unread else "") + (f"獎勵圖不認得 {unknown}(templates\\mission_reward\\)" if unknown else ""))
        return 0
    finally:
        gamelock.drop(LOCK, LOCK_TEXT)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:              # noqa: BLE001
        print(f"需要AI:週任務例外 {e}")
        gamelock.drop(LOCK, LOCK_TEXT)      # 只刪自己的(2026-12-28 以前連線逾時會把巡場的 lock 刪掉)
        wake(f"週任務腳本例外:{e}"[:200])
        sys.exit(1)

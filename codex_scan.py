# -*- coding: utf-8 -*-
"""逐頁掃圖鑑,判斷每格是否已收集(灰色剪影=沒有),輸出已收集品種名單。唯讀,不點格子。
用法:  python codex_scan.py money|blue
  它自己建/刪 busy.lock / busy_money.lock;不要先建 lock(有新鮮 lock 就會直接略過,結束代碼 1)。
輸出 codex_<acct>.json:{"read_at","vol_counts":{卷:數},"collected":[{pNo,name,list}],"missing_count"}
2026-12-14:開始前確認在豬豬小屋(不在就略過,結束代碼 2);上次已收錄的這次有任何一種沒掃到(圖鑑只增不減 = 沒開到圖鑑/畫面不對)
  → 不覆蓋 codex_<acct>.json,另存 codex_<acct>_bad.json,印「需要AI」,結束代碼 3。
"""
import sys, os, json, time, subprocess, math
import cv2, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ADB = r"C:\Program Files\BlueStacks_polar\HD-Adb.exe"
DEV = {"money": "127.0.0.1:16416", "blue": "127.0.0.1:16384"}[sys.argv[1]]
ACCT = sys.argv[1]
os.environ["MUMU_DEV"] = DEV        # clean.py 用這個決定連哪一台,要在 import 前設
import clean as C
from codex_sync import turn_page
C.TPL_TAB, C.TPL_NO, C.TPL_PANEL = (C.imread(os.path.join(C.TPL, f)) for f in ("tab_pen.png", "btn_no.png", "panel_time.png"))
VOLS = {1: 36, 2: 42, 3: 36, 4: 24, 5: 36, 6: 12}
CODEX_TAB, PEN_TAB, NEXT_PAGE = (785, 205), (335, 205), (840, 770)
TAB_X = {1: 120, 2: 320, 3: 540}; TAB_SX = {4: 100, 5: 320, 6: 530}; TAB_Y = 1350
SLOT_XS, SLOT_YS = (115, 465), (370, 648, 925)

def adb(*a): return subprocess.run([ADB, "-s", DEV, *a], capture_output=True, timeout=30)
def tap(x, y, w=1.2): adb("shell", "input", "tap", str(x), str(y)); time.sleep(w)
def shot():
    r = adb("exec-out", "screencap", "-p")
    return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)

def collected(img, slot):
    col, row = (slot - 1) % 2, (slot - 1) // 2
    x0, y0 = SLOT_XS[col], SLOT_YS[row]
    box = img[y0:y0 + 222, x0:x0 + 345].astype(int)
    bg = box[3, 3]
    near = (np.abs(box - bg).sum(axis=2) <= 40).astype(np.uint8)
    _, lab = cv2.connectedComponents(near, connectivity=4)
    edge = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1]); edge.discard(0)
    isbg = np.isin(lab, list(edge)) & (near == 1)
    a = ~isbg
    if a.sum() < 500: return None   # 空格
    gray = cv2.cvtColor(box.astype(np.uint8), cv2.COLOR_BGR2GRAY)[a]
    return float(gray.std())

about = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8-sig"))
cols = about["cols"]; iN, iL = cols.index("name"), cols.index("list")
table = {}
for row in about["pigs"]:
    v, p, s = (int(x) for x in str(row[iL]).split())
    table[(v, p, s)] = (row[0], row[iN])

LOCK = os.path.join(HERE, "busy_money.lock" if ACCT == "money" else "busy.lock")
if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < 1800:
    print("lock 存在(巡場中),略過:" + open(LOCK, encoding="utf-8").read()); sys.exit(1)
open(LOCK, "w", encoding="utf-8").write("圖鑑掃描")
import atexit; atexit.register(lambda: os.path.exists(LOCK) and os.remove(LOCK))
subprocess.run([ADB, "connect", DEV], capture_output=True, timeout=20)
_tab = cv2.imdecode(np.fromfile(os.path.join(HERE, "templates", "tab_pen.png"), np.uint8), cv2.IMREAD_COLOR)
_img = shot()
if _img is None or _tab is None or cv2.minMaxLoc(cv2.matchTemplate(_img[150:260, 200:480], _tab, cv2.TM_CCOEFF_NORMED))[1] < 0.9:
    print("畫面不在豬豬小屋,略過(不點任何東西)"); sys.exit(2)
res, vc, dbg = [], {}, []
for vol, total in VOLS.items():
    if C.goto_tab("codex") is None:         # 2026-12-22:先關掉蓋住的通知;開不了圖鑑就不掃,免得把別的畫面當圖鑑
        C.goto_tab("pen")
        print("需要AI:圖鑑開不起來(有視窗關不掉),這次沒掃"); sys.exit(3)
    if vol in TAB_X: tap(TAB_X[vol], TAB_Y, 1.5)
    else:
        adb("shell", "input", "swipe", "800", str(TAB_Y), "200", str(TAB_Y), "400"); time.sleep(1)
        tap(TAB_SX[vol], TAB_Y, 1.5)
    pages = math.ceil(total / 6)
    for page in range(1, pages + 1):
        if page > 1 and not turn_page(shot, lambda: tap(*NEXT_PAGE, 1.3)):   # 2026-12-22:確認真的翻頁了
            print(f"需要AI:第{vol}卷翻不到第{page}頁,這次沒掃完(沒覆蓋 codex_{ACCT}.json)")
            C.goto_tab("pen"); sys.exit(3)
        img = shot()
        for slot in range(1, 7):
            if (page - 1) * 6 + slot > total: break
            sd = collected(img, slot)
            key = (vol, page, slot)
            info = table.get(key)
            ok = sd is not None and sd > 18
            dbg.append([vol, page, slot, None if sd is None else round(sd, 1), info[1] if info else None])
            if ok:
                vc[vol] = vc.get(vol, 0) + 1
                res.append({"pNo": info[0] if info else None, "name": info[1] if info else f"(未知 {vol}-{page}-{slot})", "list": f"{vol}-{page}-{slot}"})
    print("vol", vol, vc.get(vol, 0), flush=True)
if C.goto_tab("pen") is None:
    print("需要AI:掃完回不到豬豬小屋(有視窗關不掉)")
out ={"read_at": time.strftime("%Y-%m-%d %H:%M"), "vol_counts": vc, "total": len(res), "collected": res, "debug_std": dbg}
OUT = os.path.join(HERE, f"codex_{ACCT}.json")
try:
    prev = {c["list"]: c["name"] for c in json.load(open(OUT, encoding="utf-8-sig")).get("collected", [])}
except (OSError, ValueError):
    prev = {}
gone = [n for k, n in prev.items() if k not in {c["list"] for c in res}]
if gone:                                    # 2026-12-25:原本只看總數少 3 種以上,翻頁錯位時總數反而變多、漏掉
    json.dump(out, open(os.path.join(HERE, f"codex_{ACCT}_bad.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"需要AI:上次有的 {len(gone)} 種這次沒掃到:{'、'.join(gone[:5])}(圖鑑不會減少,多半是翻頁錯位,重掃一次)→ 沒覆蓋 codex_{ACCT}.json,結果在 codex_{ACCT}_bad.json")
    sys.exit(3)
json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("total", len(res), vc)
print("→ 名單更新了:接著跑 python codex_web_sync.py(之前印過的 WEB_TODO 已過期)")

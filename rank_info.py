"""開「場主資訊」截圖後關掉,給日報讀升級進度(出貨、圖鑑、出產次數)。只看不買。
用法:  python rank_info.py [money]   → captures\\rank_ai.png / rank_money.png(+ plaza_*、codex_tabs1_/2_*)
自動巡場的 lock 會等它結束(最多 10 分鐘);AI 巡場的 lock 或畫面不在豬豬小屋時不點任何東西。結束代碼:0 = 已截圖;1 = 略過。
2026-12-14:點頭像後先比對「場主資訊」標題(templates\\rank_title.png)和證明面(rank_cert.png);
  場主資訊有證明/勳章兩面,開在勳章面就點空白處 (240,675) 翻回;都不對就不存檔、回小屋;
  截圖後用 Windows OCR 讀數字,印出 OCR_SET=python account_state.py set …(AI 看圖核對、補上讀不到的欄位再執行)。
"""
import os, re, subprocess, sys, time

MONEY = len(sys.argv) > 1 and sys.argv[1].lower() == "money"
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
sys.stdout.reconfigure(encoding="utf-8")

import cv2  # noqa: E402
import clean as C  # noqa: E402

LOCK = os.path.join(C.HERE, "busy_money.lock" if MONEY else "busy.lock")
SFX = "money" if MONEY else "ai"
SHOT = os.path.join(C.HERE, "captures", f"rank_{SFX}.png")
BAD = os.path.join(C.HERE, "captures", f"rank_{SFX}_bad.png")
AVATAR, CLOSE_X, PEN_TAB = (95, 80), (745, 367), (335, 205)
TITLE_BOX = (200, 280, 700, 460)          # 標題「場主資訊」搜尋範圍 x0, y0, x1, y1


def locked():
    """回傳新鮮 lock 的內容;沒有 lock → None。"""
    try:
        if time.time() - os.path.getmtime(LOCK) < 30 * 60:
            return open(LOCK, encoding="utf-8").read()
    except OSError:
        pass
    return None


FLIP = (240, 675)                         # 勳章面兩個勳章之間的空白:點了翻回證明面(點到勳章會開勳章說明)


def is_rank(img, tpl):
    if img is None or tpl is None:
        return False
    x0, y0, x1, y1 = TITLE_BOX
    return cv2.minMaxLoc(cv2.matchTemplate(img[y0:y1, x0:x1], tpl, cv2.TM_CCOEFF_NORMED))[1] >= 0.85


def is_cert(img, tpl):
    """場主資訊有兩面:證明(有數字)/ 勳章。證明面有藍色「養豬場主證明」帶子(templates\\rank_cert.png)。"""
    if img is None or tpl is None:
        return False
    # 2026-12-19:升級後證書帶子變紅/金色,原本只比藍色帶子會誤判 → 改比白字(二值化,與帶子顏色無關)
    def _bin(i):
        return cv2.threshold(cv2.cvtColor(i, cv2.COLOR_BGR2GRAY), 215, 255, cv2.THRESH_BINARY)[1]
    return cv2.minMaxLoc(cv2.matchTemplate(_bin(img[450:700, 150:750]), _bin(tpl), cv2.TM_CCOEFF_NORMED))[1] >= 0.85


def ocr_lines(path):
    """ocr_boxes.ps1 → [(x, y, 去空白文字)];失敗回傳 []。"""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(C.HERE, "ocr_boxes.ps1"), "-img", os.path.abspath(path)],
                           capture_output=True, timeout=60)
        text = r.stdout.decode("utf-8", errors="replace")
    except Exception:                       # noqa: BLE001
        return []
    out = []
    for ln in text.splitlines():
        m = re.match(r"(\d+),(\d+),\d+,\d+\t(.*)", ln)
        if m:
            out.append((int(m.group(1)), int(m.group(2)), re.sub(r"\s+", "", m.group(3))))
    return out


def ocr_rank(path):
    """場主資訊數字。各欄位的數值在標籤正下方(900x1600 座標),依欄(x)與列(y)取。"""
    lines = ocr_lines(path)
    cells = {  # 欄位: (x 範圍, y 範圍, 規則)
        "days": ((60, 320), (840, 900), r"^(\d+)天"),
        "codex": ((320, 580), (840, 900), r"^(\d+)/186"),
        "breed": ((580, 840), (835, 900), r"^(\d+)次"),
        "ship_heads": ((60, 320), (925, 990), r"^(\d+)頭"),
        "ship_pt": ((320, 580), (925, 990), r"^(\d+)pt"),
        "rank": ((580, 840), (925, 990), r"^(\d+)$"),
    }
    got = {}
    for k, ((x0, x1), (y0, y1), pat) in cells.items():
        for x, y, t in lines:
            if x0 <= x < x1 and y0 <= y < y1 and (m := re.search(pat, t)):
                got[k] = int(m.group(1))
                break
    miss = [k for k in cells if k not in got]
    if miss:                                # 整張讀漏的(單一數字「4次」常漏)→ 切那一格放大 3 倍再讀
        img = C.imread(path)
        tmp = os.path.join(C.HERE, "captures", f"rank_cell_{SFX}.png")
        for k in miss:
            (x0, x1), (y0, y1), pat = cells[k]
            for f in (1, 3):                # 只切數值那一列(不含標籤),白邊;1 倍、3 倍各試一次
                cell = cv2.resize(img[y0 + 8:y1, x0 + 10:x1], None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
                C.imwrite(tmp, cv2.copyMakeBorder(cell, 60, 60, 60, 60, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
                hit = next((m for _, _, t in ocr_lines(tmp) if (m := re.search(pat.replace("^", ""), t))), None)
                if hit:
                    got[k] = int(hit.group(1))
                    break
    up = {}
    for x, y, t in lines:
        if 1100 <= y <= 1300:
            if (m := re.search(r"總出貨頭數(\d+)頭", t)):
                up["ship"] = int(m.group(1))
            elif (m := re.search(r"\((\d+)種\)", t)):
                up["codex"] = int(m.group(1))
            elif (m := re.search(r"配種次數(\d+)次", t)):
                up["breed"] = int(m.group(1))
    return got, up


def ocr_plaza(path):
    for x, y, t in ocr_lines(path):
        if y > 1100 and (m := re.search(r"(\d+)/(\d+)頭", t)):
            return f"{m.group(1)}/{m.group(2)}"
    return None


RETRY = "retry"                           # 畫面被視窗蓋住、沒開到證明面 → 等一下再來一次
TRIES, RETRY_WAIT = 3, 45


def main():
    """2026-12-22:BLUE 曾連續幾天沒讀到 → 畫面問題最多試 3 次(中間隔 45 秒,lock 已放)。被別的 AI 占用不重試。"""
    for i in range(1, TRIES + 1):
        rc = attempt()
        if rc != RETRY:
            return rc
        if i < TRIES:
            print(f"第 {i} 次沒讀到,{RETRY_WAIT} 秒後再試")
            time.sleep(RETRY_WAIT)
    print(f"試了 {TRIES} 次都沒讀到場主資訊 → 日報寫沒讀到")
    return 1


def attempt():
    for _ in range(60):
        if "(自動)" not in (locked() or ""):
            break
        time.sleep(10)
    if locked() is not None:
        print("巡場中(lock 存在),略過")
        return 1
    open(LOCK, "w", encoding="utf-8").write("場主資訊(自動)")
    try:
        C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
        C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
        C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
        C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
        tpl = C.imread(os.path.join(C.TPL, "rank_title.png"))
        cert = C.imread(os.path.join(C.TPL, "rank_cert.png"))
        img = C.screen()
        if img is None or not C.pen_tab(img):       # 停在別的分頁或有通知視窗 → 先回小屋
            img = C.goto_tab("pen")
        if img is None:
            print("畫面不在豬豬小屋")
            return RETRY
        ok = False
        for attempt in range(2):
            C.tap(*AVATAR)
            time.sleep(2.5)
            img = C.screen()
            if is_rank(img, tpl):
                for _ in range(2):           # 開在勳章面(12/14 兩次)→ 點空白處翻回證明面
                    if is_cert(img, cert):
                        ok = True
                        break
                    C.tap(*FLIP)
                    time.sleep(2.0)
                    img = C.screen()
                if ok:
                    break
            C.tap(*CLOSE_X)                  # 開到別的畫面 / 翻不回來 → 關掉、回小屋再試一次
            time.sleep(1.5)
            C.tap(*PEN_TAB)
            time.sleep(2.0)
        if not ok:
            if img is not None:
                C.imwrite(BAD, img)
            print(f"點頭像沒有開到場主資訊的證明面(看 {BAD}),這次不截圖;舊的 rank_{SFX}.png 保留(日期是舊的 → 日報寫沒讀到)")
            C.tap(*PEN_TAB)
            time.sleep(1.5)
            return RETRY
        C.imwrite(SHOT, img)
        C.tap(*CLOSE_X)
        time.sleep(1.5)
        print(f"已截圖 {SHOT}")
        # 2026-12-14:順便截 廣場(頭數)與圖鑑各卷卷標(x/總數,卷標列分兩張),給 account_state 更新用;最後回小屋
        plaza = os.path.join(C.HERE, "captures", f"plaza_{SFX}.png")
        try:
            # 2026-12-22:goto_tab 會先關掉蓋住的通知(廣場「租借的豬已經回來啦」曾讓後面全部卡住)
            img = C.goto_tab("plaza")
            C.imwrite(plaza, img if img is not None else C.screen())
            img = C.goto_tab("codex")
            C.imwrite(os.path.join(C.HERE, "captures", f"codex_tabs1_{SFX}.png"), img if img is not None else C.screen())
            C.adb("shell", "input", "swipe", "800", "1360", "100", "1360", "400"); time.sleep(1.0)
            C.imwrite(os.path.join(C.HERE, "captures", f"codex_tabs2_{SFX}.png"), C.screen())
            C.adb("shell", "input", "swipe", "100", "1360", "800", "1360", "400"); time.sleep(0.8)
            print(f"已截圖 plaza_{SFX}.png / codex_tabs1_{SFX}.png / codex_tabs2_{SFX}.png")
        finally:
            if C.goto_tab("pen") is None:
                print("需要AI:截圖後回不到豬豬小屋(有視窗關不掉),先處理畫面再做圖鑑")
    finally:
        os.remove(LOCK)
    # 遊戲操作結束、lock 已放,再跑 OCR(較慢,不占著遊戲)
    got, up = ocr_rank(SHOT)
    pz = ocr_plaza(plaza)
    args = [f"{k}={v}" for k, v in got.items()]
    if pz:
        args.append(f"plaza={pz}")
    if len(up) == 3:
        args.append(f"upgrade={up['ship']},{up['codex']},{up['breed']}")
    miss = [k for k in ("days", "codex", "breed", "ship_heads", "ship_pt", "rank") if k not in got]
    miss += ([] if pz else ["plaza"]) + ["vols"] + ([] if len(up) == 3 else ["upgrade"])
    print(f"OCR_SET=python account_state.py set {'money' if MONEY else 'blue'} " + " ".join(args))
    print("OCR 讀不到(看圖補上):" + "、".join(miss) + ";OCR 讀到的也要對照截圖確認")
    return 0


if __name__ == "__main__":
    sys.exit(main())

r"""看遊戲畫面自己寫的小屋頭數(2026-12-22)。

記憶體數豬偶爾會少讀(12-21 16:24 讀成 0 頭、23:11 少 1 頭,其實都是 7/7),程式以為有空位去進貨 → 「豬豬小屋已滿」→ 叫醒 AI。
小屋下方的「飼養頭數 N/M 頭」是遊戲自己的數字(放牧中的豬也算在內),進貨前以它為準。

    label(img)      小屋右頁畫面 → (N, M);讀不到 → None
    board(img)      小屋右頁的活動看板 → 上面的字(一行一段,用 | 隔開);活動期間的進度(2027-01-01)
    full_popup(img) 進貨時跳出的「豬豬小屋已滿」視窗 → True / False(樣板 templates\pen_full.png)
"""
import os, re, subprocess, time

import cv2

import clean as C

SIGN = (370, 1250, 540, 1300)                   # 「飼養頭數 7/7 頭」的數字(小屋右頁)
BOARD = (320, 330, 590, 490)                    # 活動看板。「12345.6kg」佔 x 340~565,以前從 400 開始切會少掉最左邊一位
TMP = os.path.join(os.environ.get("TEMP", C.HERE), f"pen_label_{C.DEVICE.rsplit(':', 1)[-1]}.png")
_full = None


def _ocr(img, scale=3):
    C.imwrite(TMP, cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
    for _ in range(2):
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(C.HERE, "ocr_boxes.ps1"), "-img", TMP],
                           capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            break
        time.sleep(1)
    rows = r.stdout.decode("utf-8-sig", "ignore").replace("\r", "").splitlines()
    return "|".join(re.sub(r"\s+", "", x.split("\t", 1)[1]) for x in rows if "\t" in x)


def label(img):
    if img is None:
        return None
    try:
        t = _ocr(img[SIGN[1]:SIGN[3], SIGN[0]:SIGN[2]])
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+)/(\d+)", t.replace("I", "1").replace("l", "1").replace("O", "0"))
    if not m:
        return None
    n, cap = int(m.group(1)), int(m.group(2))
    return (n, cap) if 1 <= cap <= 12 and n <= cap else None      # 不合理的數字 = 讀錯,當作沒讀到


def board(img):
    import event_plan
    t = ""
    for k in (2, 4, 3) if img is not None else ():          # 數字沒讀到就換放大倍率再試(12 月的 33 張看板截圖,這樣全部讀得到、沒有讀錯的)
        try:
            new = _ocr(img[BOARD[1]:BOARD[3], BOARD[0]:BOARD[2]], k)
        except (OSError, subprocess.SubprocessError):
            continue
        if event_plan.face(new):
            return new
        t = t or new
    return t


def full_popup(img):
    global _full
    if img is None:
        return False
    if _full is None:
        _full = C.imread(os.path.join(C.TPL, "pen_full.png"))
    return cv2.minMaxLoc(cv2.matchTemplate(img[600:800, 200:700], _full, cv2.TM_CCOEFF_NORMED))[1] >= 0.9

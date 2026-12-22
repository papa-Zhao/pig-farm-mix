"""讀畫面左上的點數(2026-12-09,省 AI token)。
記憶體查過:遊戲沒有用明文存點數(int/字串都找不到),只有顯示用的文字標籤,和其他數字標籤分不開 → 改用數字樣板。
樣板 templates\\pt\\0~9.png(白字二值化、縮成 24x36)。7 還沒見過:只有一個字形對不上而且缺的只有 7 時,自動存成 7。
用法:
    python pt_ocr.py 圖檔(900x1600)      → 印點數
    from pt_ocr import read_pt; read_pt(img) → int 或 None
"""
import glob, os, sys
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(HERE, "templates", "pt")
ROI = (80, 140, 280, 480)               # y0, y1, x0, x1(900x1600)
_tpl = None


def _load():
    global _tpl
    _tpl = {os.path.basename(f)[0]: cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_GRAYSCALE)
            for f in glob.glob(os.path.join(TPL_DIR, "*.png"))}
    return _tpl


def glyphs(img):
    g = cv2.cvtColor(img[ROI[0]:ROI[1], ROI[2]:ROI[3]], cv2.COLOR_BGR2GRAY)
    if g[0:5].mean() > 200:              # 太亮 = 不是一般畫面(視窗蓋住等)
        return []
    _, m = cv2.threshold(g, 170, 255, cv2.THRESH_BINARY)
    _, _, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for x, y, w, h, a in st[1:]:
        if 9 <= y <= 15 and 29 <= h <= 36 and 8 <= w <= 30:     # 「pt」字比較矮,不算
            out.append((x, cv2.resize(m[y:y + h, x:x + w], (24, 36))))
    return [gl for _, gl in sorted(out, key=lambda t: t[0])]


def read_pt(img):
    """點數(int);讀不出 → None。"""
    if img is None or img.shape[:2] != (1600, 900):
        return None
    tpl = _tpl or _load()
    gls = glyphs(img)
    if not gls:
        return None
    s, unknown = "", []
    for gl in gls:
        sc = {d: cv2.matchTemplate(gl, t, cv2.TM_CCOEFF_NORMED)[0][0] for d, t in tpl.items()}
        d = max(sc, key=sc.get)
        if sc[d] >= 0.8:
            s += d
        else:
            s += "?"
            unknown.append(gl)
    if unknown:
        missing = [d for d in "0123456789" if d not in tpl]
        same = all(cv2.matchTemplate(u, unknown[0], cv2.TM_CCOEFF_NORMED)[0][0] > 0.85 for u in unknown)
        if len(missing) == 1 and same:
            cv2.imencode(".png", unknown[0])[1].tofile(os.path.join(TPL_DIR, missing[0] + ".png"))
            _load()
            s = s.replace("?", missing[0])
        else:
            return None
    return int(s) if s.isdigit() and len(s) <= 7 else None


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for f in sys.argv[1:]:
        print(f, read_pt(cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)))

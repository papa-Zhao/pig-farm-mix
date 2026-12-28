"""從 MuMu 遊戲記憶體(唯讀)找小屋裡的物件,用來找便便。
用法:
    python mumu_poop.py census          # 列出小屋地面範圍內所有物件,依類別(vptr)分組
    python mumu_poop.py census --save X # 同上並存成 X.json(比較有便便/沒便便用)
    python mumu_poop.py diff A B        # 比較兩次 census:哪個類別的數量/位置變了
"""
import json, struct, sys, time
import numpy as np
from mumu_mem import pid, maps, read, read_many

VT_LO, VT_HI = 0x4000229e5000, 0x400022ac2000   # 遊戲主程式(arm64 via houdini)的 vtable 所在區段
S = 2.8125                                       # 遊戲座標 → 900x1600 螢幕


def heap_regions(p):
    return [(s, e) for s, e, perm, name in maps(p) if perm.startswith("rw") and "scudo:primary" in name]


def to_screen(x, y):
    return S * x, 1600 - S * y


PEN_AREA = (1, 320, 130, 345)   # 小屋地面(螢幕 y 630~1235)


def census(p, regs=None, area=PEN_AREA):
    """回傳 {vptr: [(addr, x, y), ...]},位置在 +0x50。"""
    x0, x1, y0, y1 = area
    out = {}
    regs = regs or heap_regions(p)
    for (s, e), d in zip(regs, read_many(p, regs)):
        n = len(d) // 8 * 8
        if n < 0x60:
            continue
        q = np.frombuffer(d[:n], np.uint64)
        f = np.frombuffer(d[:n], np.float32)
        idx = np.nonzero((q >= VT_LO) & (q < VT_HI))[0]
        idx = idx[idx + 11 < len(q)]
        xs = f[(idx + 10) * 2]; ys = f[(idx + 10) * 2 + 1]
        ok = (xs >= x0) & (xs <= x1) & (ys >= y0) & (ys <= y1) & np.isfinite(xs) & np.isfinite(ys)
        for i, x, y in zip(idx[ok], xs[ok], ys[ok]):
            out.setdefault(int(q[i]), []).append((s + 8 * int(i), float(x), float(y)))
    return out


POOP_VPTR = 0x400022a05778   # 便便物件(2026-12-09 實測:點掉一坨就少一個,位置和畫面吻合)
PEN_DX, PEN_DY = -900, 8      # 小屋圖層:螢幕 = (2.8125x - 900, 1600 - 2.8125y + 8)


def ensure_root():
    """MuMu 重開後 adb root 會掉,maps 讀不到就重新 root。"""
    import subprocess, mumu_mem as mm
    p = pid()
    if maps(p):
        return p
    try:   # adbd 重啟時這個指令常會卡住,逾時也照樣往下重連
        subprocess.run([mm.ADB, "-s", mm.DEV, "root"], capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(6)
    subprocess.run([mm.ADB, "disconnect", mm.DEV], capture_output=True, timeout=20)
    subprocess.run([mm.ADB, "connect", mm.DEV], capture_output=True, timeout=20)
    time.sleep(2)
    p = pid()
    if not maps(p):
        raise RuntimeError("adb root 失敗,讀不到記憶體")
    return p


# 2026-12-11 小屋擴張到 6 頭後可左右滑動:豬和便便的 parent 就是小屋圖層(+0x190),
# 圖層 x 在右頁(平常畫面,有卡車)= 0、左頁 = 159.9。上面的換算一律是「右頁座標」(左頁的東西 x 會是負的),
# 實際螢幕 x = 右頁座標 x + S * 圖層 x。
PIG_VPTR = 0x400022a0fad0
PARENT_OFF = 0x190
_PTR = 0x00FFFFFFFFFFFFFF


def pen_layer(p):
    """小屋圖層的位址;小屋裡沒有豬也沒有便便(或圖層值不合理)→ None。"""
    c = census(p, area=(-5000, 5000, -5000, 5000))
    for a, _, _ in c.get(PIG_VPTR, []) + c.get(POOP_VPTR, []):
        layer = struct.unpack("<Q", read(p, a + PARENT_OFF, 8))[0] & _PTR
        try:
            if -30 <= layer_x(p, layer) <= 200:
                return layer
        except (OSError, struct.error):
            continue
    return None


def layer_x(p, layer):
    return struct.unpack("<f", read(p, layer + 0x50, 4))[0]


# 2026-12-11:小屋圖層的固定子物件(背景、卡車、信箱、空調、頭數牌…),tag 在 +0x1a0
NODE_VPTR = 0x400022a31890
AIRCON_TAG = 10025
SWEEPER_TAG = 198       # 便便掃除機(2026-12-14:BLUE 有裝、賺錢號沒裝的對照;位置跟小屋左上那台紅色掃除機吻合)


def pen_node(tag):
    """小屋圖層有沒有這個固定物件 → True / False;找不到圖層(沒豬也沒便便)→ None。"""
    p = ensure_root()
    layer = pen_layer(p)
    if layer is None:
        return None
    for d in read_many(p, heap_regions(p)):
        q = np.frombuffer(d[:len(d) // 8 * 8], np.uint64)
        for i in np.nonzero(q == np.uint64(NODE_VPTR))[0]:
            o = int(i) * 8
            if o + 0x1a4 > len(d):
                continue
            if (struct.unpack_from("<Q", d, o + PARENT_OFF)[0] & _PTR == layer
                    and struct.unpack_from("<i", d, o + 0x1a0)[0] == tag):
                return True
    return False


def poop_screen():
    """從記憶體讀便便位置,回傳 [(x, y)] 右頁座標(900x1600;左頁的 x < 0)。讀不到會丟例外。"""
    p = ensure_root()
    c = census(p, area=(-5000, 5000, -5000, 5000))
    return [(S * x + PEN_DX, 1600 - S * y + PEN_DY) for _, x, y in c.get(POOP_VPTR, [])]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "census"
    if cmd == "census":
        p = pid(); t = time.time()
        c = census(p, area=(-2000, 2000, -2000, 2000)) if "--all" in sys.argv else census(p)
        print(f"pid {p}  {len(c)} 類  {sum(map(len, c.values()))} 個  {time.time() - t:.1f}s")
        for v, items in sorted(c.items(), key=lambda kv: len(kv[1])):
            if len(items) <= 12:
                pts = " ".join(f"({to_screen(x, y)[0]:.0f},{to_screen(x, y)[1]:.0f})" for _, x, y in items)
                print(f"{v:#x} x{len(items)}: {pts}")
        if "--save" in sys.argv:
            name = sys.argv[sys.argv.index("--save") + 1]
            json.dump({hex(k): v for k, v in c.items()}, open(name + ".json", "w"))
    elif cmd == "diff":
        a = json.load(open(sys.argv[2] + ".json")); b = json.load(open(sys.argv[3] + ".json"))
        for k in sorted(set(a) | set(b)):
            na, nb = len(a.get(k, [])), len(b.get(k, []))
            if na != nb:
                pts = " ".join(f"({to_screen(x, y)[0]:.0f},{to_screen(x, y)[1]:.0f})" for _, x, y in b.get(k, [])[:12])
                print(f"{k} {na} -> {nb}  {pts}")


if __name__ == "__main__":
    main()

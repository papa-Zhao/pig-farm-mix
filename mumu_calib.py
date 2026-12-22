"""校正:豬 Node 的 _position(+0x50) ↔ 螢幕上豬的位置。只讀。"""
import sys, time, struct, subprocess
import numpy as np, cv2
from mumu_mem import pid, maps, read, sh, ADB, DEV

exec(open("mumu_pigs.py", encoding="utf-8-sig").read().split("for rep in range")[0].replace(
    'if "--tap" in sys.argv', 'if False'))
import hunt

if "--tap" in sys.argv:
    sh(f"input tap 325 {sys.argv[sys.argv.index('--tap') + 1]}"); time.sleep(1.5)

nodes = set()
for rep in range(4):
    for addr, dur, el, a0, a1, sp in scan():
        d = read(p, a0, 0x80)
        if len(d) < 0x80:
            continue
        fl = struct.unpack_from("<32f", d)
        if abs(fl[0x4c // 4] - 1.4) < 1e-4:
            nodes.add(struct.unpack_from("<Q", d, 0x30)[0])
    print("rep", rep, "nodes", len(nodes))
    if len(nodes) >= 5:
        break
nodes = sorted(nodes)


def positions():
    out = []
    for n in nodes:
        d = read(p, n + 0x50, 8)
        out.append(struct.unpack("<2f", d) if len(d) == 8 else (np.nan, np.nan))
    return out


def screencap():
    r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap -p"], capture_output=True, timeout=10)
    return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)


samples = []
for k in range(12):
    a = positions(); img = screencap(); b = positions()
    pigs = hunt.find_single_pigs(img)[0]
    pos = [((x1 + x2) / 2, (y1 + y2) / 2, abs(x1 - x2) + abs(y1 - y2)) for (x1, y1), (x2, y2) in zip(a, b)]
    samples.append((pos, [tuple(map(float, q)) for q in pigs]))
    print(k, "mem", [(round(x), round(y), round(dd)) for x, y, dd in pos], "screen", [(round(x), round(y)) for x, y in pigs])

# 擬合 X = s*x + bx, Y = -s*y + by (先用 s=2.8125 猜,再最小平方)
s, bx, by = 2.8125, 0.0, 1600.0
# 粗估偏移:所有 (mem,screen) 配對的差的眾數
diffs = []
for pos, pigs in samples:
    for x, y, dd in pos:
        if dd > 15 or np.isnan(x):
            continue
        for X, Y in pigs:
            diffs.append((X - s * x, Y + s * y))
diffs = np.array(diffs)
H, xe, ye = np.histogram2d(diffs[:, 0], diffs[:, 1], bins=[np.arange(-600, 600, 20), np.arange(0, 2400, 20)])
i, j = np.unravel_index(H.argmax(), H.shape)
bx, by = xe[i] + 10, ye[j] + 10
print("rough offset", bx, by, "votes", H.max())
for it in range(3):
    A, B = [], []
    for pos, pigs in samples:
        for x, y, dd in pos:
            if dd > 15 or np.isnan(x) or not pigs:
                continue
            gx, gy = s * x + bx, -s * y + by
            dist = [np.hypot(X - gx, Y - gy) for X, Y in pigs]
            m = int(np.argmin(dist))
            if dist[m] < 60:
                A.append((x, y)); B.append(pigs[m])
    A = np.array(A); B = np.array(B)
    # X = sx*x + bx ; Y = sy*y + by
    sx, bx = np.polyfit(A[:, 0], B[:, 0], 1)
    sy, by = np.polyfit(A[:, 1], B[:, 1], 1)
    s = (abs(sx) + abs(sy)) / 2
    res = np.hypot(B[:, 0] - (sx * A[:, 0] + bx), B[:, 1] - (sy * A[:, 1] + by))
    print(f"iter {it}: n={len(A)} sx={sx:.4f} bx={bx:.1f} sy={sy:.4f} by={by:.1f} resid med={np.median(res):.1f} p90={np.percentile(res, 90):.1f}")

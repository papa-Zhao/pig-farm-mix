"""從活的 MoveTo 找到豬 Node,找出 Node 裡 _position 的偏移。只讀。"""
import sys, time, struct
import numpy as np
from mumu_mem import pid, maps, read, sh

exec(open("mumu_pigs.py", encoding="utf-8-sig").read().split("for rep in range")[0].replace(
    'if "--tap" in sys.argv', 'if False'))  # 取得 scan(), p, ptr_ok

if "--tap" in sys.argv:
    sh(f"input tap 325 {sys.argv[sys.argv.index('--tap') + 1]}"); time.sleep(1.5)

for rep in range(4):
    live = []
    for addr, dur, el, a0, a1, sp in scan():
        d = read(p, a0, 0x80)
        if len(d) < 0x80:
            continue
        fl = struct.unpack_from("<32f", d)
        if abs(fl[0x4c // 4] - 1.4) < 1e-4 and 0 < el < dur:
            live.append((a0, d))
    print("rep", rep, "live MoveTo", len(live))
    if live:
        break
for a0, d in live:
    print(f"MoveTo@{a0:#x}")
    qs = struct.unpack_from("<16Q", d)
    fl = struct.unpack_from("<32f", d)
    prev = fl[0x4c // 4 + 9: 0x4c // 4 + 11]
    print("   prevPos", prev, "end", fl[0x4c // 4 + 12: 0x4c // 4 + 14])
    for o, q in [(6, qs[6])]:
        if not ptr_ok(q):
            continue
        nd = read(p, q, 0x600)
        if len(nd) < 0x600:
            continue
        nf = np.frombuffer(nd, np.float32)
        for j in range(len(nf) - 1):
            if abs(nf[j] - prev[0]) < 40 and abs(nf[j + 1] - prev[1]) < 40:
                print(f"   ptr@+{o*8:#x} -> {q:#x} has pos at +{j*4:#x}: {nf[j]:.2f},{nf[j+1]:.2f}")

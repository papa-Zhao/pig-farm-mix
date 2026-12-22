"""找 cocos2d Sequence(MoveBy, CallFunc) 物件(豬的移動),讀出 MoveBy 位移。只讀。
用法: python mumu_pigs.py [--tap Y]"""
import sys, time, struct
import numpy as np
from mumu_mem import pid, maps, read, sh

if "--tap" in sys.argv:  # --tap Y : 按「好」(x=325, y=Y)
    i = sys.argv.index("--tap"); y = sys.argv[i + 1]; del sys.argv[i:i + 2]
    sh(f"input tap 325 {y}"); time.sleep(1.5)

p = pid()
regs = [(s, e) for s, e, perm, name in maps(p) if perm.startswith("rw") and "scudo:primary" in name]


def ptr_ok(a):
    return 0x7b0000000000 < a < 0x7c0000000000


def scan():
    out = []
    for s, e in regs:
        d = read(p, s, e - s)
        n = len(d) // 8 * 8
        u = np.frombuffer(d[:n], np.uint32)
        f = u.view(np.float32)
        q = np.frombuffer(d[:n], np.uint64)
        # 候選: duration(f[i]) 0.2..5, elapsed(f[i+1]) 0..dur+0.2, a0/a1 = 指標, split 0..1
        dur = f[:-8]; el = f[1:-7]
        with np.errstate(all="ignore"):
            m = (dur > 0.2) & (dur < 5) & (el >= 0) & (el <= dur + 0.2)
        for i in np.nonzero(m)[0]:
            if (i + 3) % 2:
                continue
            a0 = int(q[(i + 3) // 2]); a1 = int(q[(i + 5) // 2])
            sp = float(f[i + 7])
            if not (ptr_ok(a0) and ptr_ok(a1) and 0.01 < sp <= 1.0):
                continue
            out.append((s + 4 * i, float(dur[i]), float(el[i]), a0, a1, sp))
    return out


for rep in range(3):
  t0 = time.time()
  hits = scan()
  print("== rep", rep)
  for addr, dur, el, a0, a1, sp in hits:
    d = read(p, a0, 0x80)
    if len(d) < 0x80:
        continue
    fl = struct.unpack_from("<32f", d)
    k = [j for j in range(32) if abs(fl[j] - dur * sp) < 1e-4]
    if k and 0 < el < dur:
        j = k[0]
        print(f"seq@{addr:#x} dur={dur:.3f} el={el:.3f} sp={sp:.2f} in@+{4*j:#x}: " + " ".join(f"{v:.5g}" for v in fl[j + 1:j + 14]))
sys.exit()
hits = scan()
print("scan", round(time.time() - t0, 2), "s seq-like", len(hits))
for addr, dur, el, a0, a1, sp in hits:
    d = read(p, a0, 0x80)
    if len(d) < 0x80:
        continue
    fl = struct.unpack_from("<32f", d)
    # 在 a0 物件裡找 duration = dur*sp
    k = [j for j in range(32) if abs(fl[j] - dur * sp) < 1e-4]
    tag = ""
    if k:
        j = k[0]
        tag = f"inner dur@+{4*j:#x} next: " + " ".join(f"{v:.4g}" for v in fl[j + 1:j + 14])
    if tag: print(f"seq@{addr:#x} dur={dur:.3f} el={el:.3f} split={sp:.3f}  {tag}")

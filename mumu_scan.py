"""差分掃描:找遊戲原生記憶體中「隨時間遞增」的 float(cocos2d ActionInterval::_elapsed)。只讀。
用法: python mumu_scan.py  (會在 MuMu 按「好」開一局,然後掃描)"""
import re, time, sys, json
import numpy as np
from mumu_mem import sh, pid, maps, read

KEEP = re.compile(sys.argv[sys.argv.index("--re") + 1] if "--re" in sys.argv else r"scudo|Mem_0x|^$|malloc|\.bss|libcocos")


def regions(p):
    out = []
    for s, e, perm, name in maps(p):
        if not perm.startswith("rw"):
            continue
        if not KEEP.search(name.strip()):
            continue
        out.append((s, e, name.strip()))
    return out


def scan_chunk(p, s, size):
    t0 = time.time(); a = read(p, s, size); t1 = time.time(); b = read(p, s, size); t2 = time.time()
    n = min(len(a), len(b)) // 4 * 4
    if n == 0:
        return [], t2 - t0
    fa = np.frombuffer(a[:n], np.float32); fb = np.frombuffer(b[:n], np.float32)
    dt = (t2 - t0) / 2
    with np.errstate(all="ignore"):
        d = fb - fa
        m = np.isfinite(fa) & np.isfinite(fb) & (fa >= 0) & (fa < 5) & (d > 0.02) & (d < 3)
    idx = np.nonzero(m)[0]
    res = []
    for i in idx:
        lo = max(0, i - 12); hi = min(len(fb), i + 20)
        res.append({"addr": s + 4 * int(i), "a": float(fa[i]), "b": float(fb[i]), "dt": dt,
                    "ctx": [float(x) for x in fb[lo:hi]], "ctx_i": int(i - lo)})
    return res, t2 - t0


if __name__ == "__main__":
    start_round = "--noround" not in sys.argv
    p = pid()
    regs = regions(p)
    print("regions", len(regs), "MB", sum(e - s for s, e, _ in regs) >> 20)
    if start_round:
        sh("input tap 325 885"); time.sleep(0.5)
    CH = 8 << 20
    found = []
    tstart = time.time()
    for s, e, name in sorted(regs, key=lambda r: r[1] - r[0]):
        a = s
        while a < e:
            size = min(CH, e - a)
            r, took = scan_chunk(p, a, size)
            for x in r:
                x["region"] = name
            found += r
            a += size
    print("scan took", round(time.time() - tstart, 1), "s, candidates", len(found))
    json.dump(found, open("debug/memscan_cands.json", "w"))
    # 有 duration 在前一格的
    good = [f for f in found if any(0.2 < f["ctx"][f["ctx_i"] - k] < 5 and f["ctx"][f["ctx_i"] - k] >= f["b"] for k in (1, 2) if f["ctx_i"] - k >= 0)]
    print("with duration-like neighbour", len(good))
    for f in good[:60]:
        i = f["ctx_i"]
        print(hex(f["addr"]), f["region"][:20], f"{f['a']:.3f}->{f['b']:.3f}", "prev", [round(v, 3) for v in f["ctx"][i - 3:i]], "next", [round(v, 1) for v in f["ctx"][i + 1:i + 12]])
    # 立刻把每個候選物件(前 0x60、後 0x60)連讀 3 次,看哪些欄位在動
    import struct
    for f in good[:8]:
        base = f["addr"] - 0x60
        snaps = []
        for _ in range(3):
            snaps.append(read(p, base, 0xc0)); time.sleep(0.15)
        print("==", hex(f["addr"]))
        for o in range(0, 0xc0, 8):
            q = struct.unpack_from("<Q", snaps[0], o)[0]
            fs = [struct.unpack_from("<2f", s, o) for s in snaps]
            mark = "*" if len({s[o:o + 8] for s in snaps}) > 1 else " "
            print(f"  {o - 0x60:+5x} {mark} {q:#018x} " + " | ".join(f"{a:.4g},{b:.4g}" for a, b in fs))

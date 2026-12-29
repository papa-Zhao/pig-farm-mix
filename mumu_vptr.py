"""用豬 Node 的 vptr 掃 heap,列出所有同類物件(活的/死的)與位置。"""
import struct, time, numpy as np
from mumu_dev import heap_regions, node_pos, find_pig_nodes
from mumu_mem import pid, read
from game_layout import A

p = pid()
regs = heap_regions(p)
known = find_pig_nodes(p, regs)
print("known", [hex(n) for n in known])
vptr = struct.unpack("<Q", read(p, min(known), 8))[0] if known else A["pig"]
print("vptr", hex(vptr))
t0 = time.time()
found = []
for s, e in regs:
    d = read(p, s, e - s)
    n = len(d) // 8 * 8
    q = np.frombuffer(d[:n], np.uint64)
    for i in np.nonzero(q == vptr)[0]:
        found.append((s, e, s + 8 * int(i)))
print("scan", round(time.time() - t0, 2), "s, objects", len(found))
for s, e, a in found:
    xy = node_pos(p, a)
    h = struct.unpack("<6Q", read(p, a, 48))
    print(f"{a:#x} region {s:#x}-{e:#x} ({(e-s)>>10}KB) pos {xy[0]:.1f},{xy[1]:.1f}  hdr {h[1]:#x}")
time.sleep(0.3)
print("moved:", [hex(a) for _, _, a in found if node_pos(p, a) != node_pos(p, a) or True][:0])
for _, _, a in found:
    a1 = node_pos(p, a); time.sleep(0.15); a2 = node_pos(p, a)
    print(hex(a), "moving" if a1 != a2 else "still")


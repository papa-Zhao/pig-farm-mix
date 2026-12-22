"""列出找到的豬 Node、位置、換算螢幕座標,並在截圖上標出來;同時傾印 Node 前 0x140 bytes 方便比較活/死的豬。"""
import struct, cv2, numpy as np, time
from mumu_dev import find_pig_nodes, heap_regions, node_pos, screencap, Touch
from mumu_mem import pid, read
import hunt

p = pid(); vis = hunt.Vision(); t = Touch()
img = screencap()
if not vis.in_game(img):
    y = vis.find(img, "btn_yes")
    if y: t.tap(*y); time.sleep(1.5)
regs = heap_regions(p)
nodes = set()
for _ in range(2):
    nodes |= find_pig_nodes(p, regs)
img = screencap()
S = 2.8125
for n in sorted(nodes):
    xy = node_pos(p, n)
    X, Y = S * xy[0], 1600 - S * xy[1]
    d = read(p, n, 0x140)
    q = struct.unpack_from("<40Q", d)
    print(f"{n:#x} pos {xy[0]:.1f},{xy[1]:.1f} -> screen {X:.0f},{Y:.0f}")
    print("   " + " ".join(f"{v:x}" for v in q[:40]))
    cv2.circle(img, (int(X), int(Y)), 12, (0, 0, 255), 3)
    cv2.putText(img, hex(n)[-5:], (int(X) + 14, int(Y)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
cv2.imwrite("captures/nodes.png", img)
t.close()

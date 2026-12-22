"""局結束(對話框出現,豬靜止)時:讀豬 Node 位置 + 截圖,存起來做校正。只讀。"""
import sys, time, struct, subprocess, json
import numpy as np, cv2
from mumu_mem import pid, maps, read, sh, ADB, DEV

exec(open("mumu_pigs.py", encoding="utf-8-sig").read().split("for rep in range")[0].replace(
    'if "--tap" in sys.argv', 'if False'))

sh("input tap 325 885"); time.sleep(1.5)
nodes = set()
t0 = time.time()
while time.time() - t0 < 7:
    for addr, dur, el, a0, a1, sp in scan():
        d = read(p, a0, 0x80)
        if len(d) == 0x80 and abs(struct.unpack_from("<f", d, 0x4c)[0] - 1.4) < 1e-4:
            nodes.add(struct.unpack_from("<Q", d, 0x30)[0])
    print("nodes", len(nodes))
nodes = sorted(nodes)


def positions():
    return [struct.unpack("<2f", read(p, n + 0x50, 8)) for n in nodes]


# 等到位置不再變(對話框)
prev = positions()
while True:
    time.sleep(0.5)
    cur = positions()
    if max(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(prev, cur)) < 0.01:
        break
    prev = cur
r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap -p"], capture_output=True, timeout=10)
open("captures/calib.png", "wb").write(r.stdout)
after = positions()
print("pos", [(round(x, 1), round(y, 1)) for x, y in cur])
print("after", [(round(x, 1), round(y, 1)) for x, y in after])
json.dump({"nodes": nodes, "pos": cur}, open("debug/calib.json", "w"))

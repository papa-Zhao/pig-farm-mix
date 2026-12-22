"""在模擬器內高頻讀豬 Node 位置,驗證每段移動是否固定 1.4 秒。只讀。
用法: python mumu_track.py [--tap Y] [秒數]"""
import sys, time, struct, subprocess, json
import numpy as np
from mumu_mem import pid, maps, read, sh, ADB, DEV

exec(open("mumu_pigs.py", encoding="utf-8-sig").read().split("for rep in range")[0].replace(
    'if "--tap" in sys.argv', 'if False'))

if "--tap" in sys.argv:
    i = sys.argv.index("--tap"); sh(f"input tap 325 {sys.argv[i + 1]}"); del sys.argv[i:i + 2]; time.sleep(1.2)
SECS = float(sys.argv[1]) if len(sys.argv) > 1 else 6

nodes = set()
for rep in range(2):
    for addr, dur, el, a0, a1, sp in scan():
        d = read(p, a0, 0x80)
        if len(d) == 0x80 and abs(struct.unpack_from("<f", d, 0x4c)[0] - 1.4) < 1e-4:
            nodes.add(struct.unpack_from("<Q", d, 0x30)[0])
nodes = sorted(nodes)
print("nodes", [hex(n) for n in nodes])
if not nodes:
    sys.exit("no nodes")
reads = " ".join(f"dd if=/proc/{p}/mem bs=8 skip={(n + 0x50) // 8} count=1 2>/dev/null;" for n in nodes)
script = f"e=$(( $(date +%s) + {int(SECS)} )); while [ $(date +%s) -lt $e ]; do date +%s%N | tr -d '\\n'; {reads} done"
r = subprocess.run([ADB, "-s", DEV, "exec-out", script], capture_output=True, timeout=SECS + 30)
raw = r.stdout
# 每筆: 19 位數字 ns + 8*len(nodes) bytes
rec = 19 + 8 * len(nodes)
rows = []
for k in range(len(raw) // rec):
    c = raw[k * rec:(k + 1) * rec]
    try:
        t = int(c[:19]) / 1e9
    except ValueError:
        print("parse fail at", k); break
    pos = [struct.unpack_from("<2f", c, 19 + 8 * j) for j in range(len(nodes))]
    rows.append((t, pos))
print("samples", len(rows), "rate", round(len(rows) / max(1e-9, rows[-1][0] - rows[0][0]), 1) if rows else 0, "Hz")
json.dump([(t, [list(q) for q in pos]) for t, pos in rows], open("debug/track.json", "w"))
# 找每隻豬速度改變的時間點
T = np.array([t for t, _ in rows]); T -= T[0]
for j in range(len(nodes)):
    P = np.array([pos[j] for _, pos in rows])
    V = np.diff(P, axis=0) / np.maximum(np.diff(T)[:, None], 1e-6)
    ch = []
    for k in range(2, len(V) - 2):
        a = V[max(0, k - 4):k].mean(0); b = V[k + 1:k + 5].mean(0)
        if np.hypot(*(a - b)) > 30:
            ch.append(T[k])
    # 合併相近的
    merged = []
    for t in ch:
        if not merged or t - merged[-1][-1] > 0.15:
            merged.append([t])
        else:
            merged[-1].append(t)
    turns = [round(float(np.mean(m)), 3) for m in merged]
    print(f"pig{j}: turns at {turns} gaps {np.round(np.diff(turns), 3).tolist()}  start {P[0].round(1).tolist()} end {P[-1].round(1).tolist()}")

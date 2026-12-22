import time
from mumu_dev import PigFinder, node_pos, find_pig_nodes
from mumu_mem import pid
p = pid()
f = PigFinder(p)
t = time.time(); live = find_pig_nodes(p, f.regs); print("live seq nodes", [hex(n) for n in live], round(time.time() - t, 1))
t = time.time(); a = f.find(full=True); print("vptr full", [hex(n) for n in a], "vptrs", [hex(v) for v in f.vptrs], round(time.time() - t, 1))
t = time.time(); b = f.find(); print("vptr hot", [hex(n) for n in b], round(time.time() - t, 2))
for n in a:
    print(hex(n), node_pos(p, n)); time.sleep(0.1); print("   ", node_pos(p, n))

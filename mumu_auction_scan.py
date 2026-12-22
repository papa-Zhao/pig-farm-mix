import sys, os, re, struct, json
sys.path.insert(0, r"C:\Users\User\Desktop\養豬場"); os.chdir(r"C:\Users\User\Desktop\養豬場")
import mumu_pig_state as S
from mumu_mem import pid, read
from mumu_dev import heap_regions, ptr_ok
p = pid()
about = {r[0]: r for r in json.load(open("pig_about.json", encoding="utf-8"))["pigs"]}
nodes = {}   # node start -> (parent, key, value)
for s, e in heap_regions(p):
    d = read(p, s, e - s)
    for q in range(32, len(d) - 64, 8):
        b = d[q]
        if b & 1: continue
        n = b >> 1
        if not (2 <= n <= 14) or d[q + 1 + n] != 0: continue
        try: k = d[q + 1:q + 1 + n].decode()
        except Exception: continue
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{1,13}", k): continue
        left, right, parent = struct.unpack_from("<QQQ", d, q - 32)
        if not ptr_ok(parent) or (left and not ptr_ok(left)) or (right and not ptr_ok(right)): continue
        v = S._sstr(p, d, q + 24)
        nodes[s + q - 32] = (parent, k, v)
print("nodes", len(nodes))
def root(a):
    seen = 0
    while a in nodes and seen < 200:
        par = nodes[a][0]
        if par not in nodes:
            return par if False else a
        a = par; seen += 1
    return a
groups = {}
for a in nodes:
    groups.setdefault(root(a), {})[nodes[a][1]] = nodes[a][2]
recs = [g for g in groups.values() if "owner" in g and ("bType" in g or "piglet" in g)]
print("records", len(recs))
for g in groups.values():
    if g.get("ownername") == (sys.argv[1] if len(sys.argv)>1 else "") :
        print("FOUND", g)
recs = []
for r in recs:
    bt = r.get("bType"); sp = about.get(int(bt)) if bt and bt.isdigit() else None
    print(r.get("no"), r.get("owner"), r.get("ownername"), r.get("limitdate"), "w", r.get("weight"), "sex", r.get("sex"), "piglet", r.get("piglet"), "rare", r.get("rare"), "food", r.get("foodtype"), "$", r.get("nowPrice"), "bType", bt, (sp[1], sp[2], sp[12], sp[8]) if sp else "")



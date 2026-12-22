"""依各種條件分組統計命中率。用法: python breakdown.py [jsonl ...]"""
import json, sys, collections

files = sys.argv[1:] or ["debug/throws.jsonl"]
R = [json.loads(l) for f in files for l in open(f, encoding="utf-8")]
print("投擲", len(R), "命中", sum(bool(r["hit"]) for r in R))


def show(name, key):
    c = collections.defaultdict(lambda: [0, 0])
    for r in R:
        k = key(r)
        c[k][0] += bool(r["hit"])
        c[k][1] += 1
    print(name, "  ".join(f"{k}:{h}/{n}({h / n:.0%})" for k, (h, n) in sorted(c.items())))


show("原因", lambda r: r["reason"][:4])
show("速度", lambda r: int(min(r["speed"], 399) // 50 * 50))
show("直走秒數", lambda r: round(min(r["straight"], 1.0), 1))
show("按住秒數", lambda r: int(r["hold"] // 2 * 2))
show("瞄準x", lambda r: int(r["aim"][0] // 150 * 150))
show("瞄準y", lambda r: int(r["aim"][1] // 100 * 100))
show("移動方向", lambda r: ("左右" if abs(r["vel"][0]) > 2 * abs(r["vel"][1]) else
                            "上下" if abs(r["vel"][1]) > 2 * abs(r["vel"][0]) else "斜"))

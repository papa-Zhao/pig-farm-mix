"""統計「豬實際位置 - 瞄準點」的誤差和命中的關係,找出真正的捕捉範圍。用法: python err_zone.py [jsonl ...]"""
import json, sys

files = sys.argv[1:] or ["debug/throws.jsonl"]
R = [json.loads(l) for f in files for l in open(f, encoding="utf-8")]
R = [r for r in R if r.get("actual")]
print("有落地位置的投擲:", len(R))


def table(name, axis, other_tol, bins):
    for lo, hi in bins:
        s = [r for r in R if lo <= r["actual"][axis] - r["aim"][axis] < hi
             and abs(r["actual"][1 - axis] - r["aim"][1 - axis]) < other_tol]
        h = sum(bool(r["hit"]) for r in s)
        print(f"{name} {lo:5}..{hi:5}: 命中 {h}/{len(s)}")


table("err_y", 1, 60, [(-200, -60), (-60, -40), (-40, -20), (-20, 0), (0, 20), (20, 40), (40, 60), (60, 200)])
table("err_x", 0, 25, [(-200, -90), (-90, -60), (-60, -30), (-30, 0), (0, 30), (30, 60), (60, 90), (90, 200)])

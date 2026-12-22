"""分析 debug\throws.jsonl:落點誤差、命中區域、不同預測倍數的效果。"""
import json, os, numpy as np
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug", "throws.jsonl")
R = [json.loads(l) for l in open(path, encoding="utf-8")]
print("throws", len(R), "hits", sum(r["hit"] for r in R))
ok = [r for r in R if r["actual"]]
print("with actual landing pos:", len(ok))
print(" hit  reason      speed  resid  err_x  err_y   (err = 豬實際位置 - 圈圈)")
for r in ok:
    e = np.array(r["actual"]) - np.array(r["aim"])
    print(f" {int(r['hit'])}   {r['reason'][:6]:6s} {r['speed']:6.0f} {r['resid']:5.1f} {e[0]:6.0f} {e[1]:6.0f}")
hits = np.array([np.array(r["actual"]) - np.array(r["aim"]) for r in ok if r["hit"]])
miss = np.array([np.array(r["actual"]) - np.array(r["aim"]) for r in ok if not r["hit"]])
if len(hits): print("hit |err| max x %.0f y %.0f" % tuple(np.abs(hits).max(0)))
if len(miss): print("miss |err| min-dist", np.round(np.sort(np.hypot(miss[:, 0] / 130, miss[:, 1] / 60)), 2))
# 不同預測倍數:用實際位置算「如果當時用 k 倍」的誤差
print("\nk   median|err|  share inside ellipse(115,55)")
for k in (0, 0.25, 0.5, 0.75, 0.9, 1.0, 1.1, 1.25):
    errs = []
    for r in ok:
        h = r["age"] + 0.48
        p = np.array(r["p0"]) + np.array(r["vel"]) * h * k
        errs.append(np.array(r["actual"]) - p)
    errs = np.array(errs)
    inside = np.mean((errs[:, 0] / 115) ** 2 + (errs[:, 1] / 55) ** 2 <= 1)
    print(f"{k:4.2f}  {np.median(np.hypot(*errs.T)):6.1f}     {inside:.0%}")

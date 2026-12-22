"""從 debug 落地畫面統計:連續數 vs 豬的數量、有沒有中間大樹、豬的速度、命中。"""
import json, sys, collections
import cv2
import numpy as np
import hunt

vis = hunt.Vision()
R = [json.loads(l) for l in open("debug/throws.jsonl", encoding="utf-8")]
c = collections.defaultdict(list)
for i, r in enumerate(R):
    im = cv2.imread(f"debug/throw{i + 1:03d}_land0.png")
    if im is None:
        continue
    s = vis.streak(im)
    if s is None:
        continue
    pigs = hunt.find_pigs(im)
    trees = [t for t in hunt.find_trees(im) if t[0] > 150]   # 左邊固定那棵以外的樹
    c[s // 5 * 5].append((len(pigs), len(trees), r["speed"], bool(r["hit"])))
for k in sorted(c):
    v = np.array(c[k], float)
    print(f"連續 {k:2}~{k + 4:2}: n={len(v):3}  豬團數 {v[:, 0].mean():.1f}  有中間樹 {v[:, 1].astype(bool).mean():.0%}"
          f"  速度中位 {np.median(v[:, 2]):.0f}  命中 {v[:, 3].mean():.0%}")

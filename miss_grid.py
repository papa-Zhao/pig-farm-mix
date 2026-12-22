"""把 debug\\throws.jsonl 裡沒套到的那幾次落地畫面拼成一張圖,標出瞄準點(紅)和豬的位置/方向(藍)。"""
import json, sys
import cv2
import numpy as np

R = [json.loads(l) for l in open("debug/throws.jsonl", encoding="utf-8")]
want_hit = len(sys.argv) > 1 and sys.argv[1] == "hit"
ims = []
for i, r in enumerate(R):
    if bool(r["hit"]) != want_hit:
        continue
    im = cv2.imread(f"debug/throw{i + 1:03d}_land0.png")
    if im is None:
        continue
    a = tuple(int(v) for v in r["aim"])
    cv2.drawMarker(im, a, (0, 0, 255), cv2.MARKER_CROSS, 40, 4)
    cv2.ellipse(im, a, (115, 55), 0, 0, 360, (0, 0, 255), 2)
    p = tuple(int(v) for v in r["p0"])
    cv2.circle(im, p, 10, (255, 0, 0), -1)
    e = (int(p[0] + r["vel"][0] * 0.6), int(p[1] + r["vel"][1] * 0.6))
    cv2.arrowedLine(im, p, e, (255, 0, 0), 3)
    if r.get("actual"):
        cv2.circle(im, tuple(int(v) for v in r["actual"]), 12, (0, 200, 0), 4)
    cv2.putText(im, f"{i + 1} v{int(r['speed'])} {r['hold']:.1f}s", (70, 600), 0, 1.5, (0, 0, 0), 3)
    ims.append(cv2.resize(im[540:1300], (300, 253)))
while len(ims) % 4:
    ims.append(np.zeros_like(ims[0]))
g = np.vstack([np.hstack(ims[k:k + 4]) for k in range(0, len(ims), 4)])
cv2.imwrite(sys.argv[2] if len(sys.argv) > 2 else "debug/grid.png", g)

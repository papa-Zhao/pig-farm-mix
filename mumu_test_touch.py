import time, cv2, numpy as np
from mumu_dev import Touch, screencap
import hunt

t = Touch()
vis = hunt.Vision()
for _ in range(5):
    img = screencap()
    if vis.in_game(img): break
    y = vis.find(img, "btn_yes")
    print("dialog, yes at", y)
    if y: t.tap(*y)
    time.sleep(1.5)
t.down(450, 1000); time.sleep(0.4)
pts = []
for dx, dy in [(0, 0), (-50, 0), (50, 0), (0, -30), (0, 30), (-50, 40), (50, -30), (0, 0)]:
    t.move(450 + dx, 1000 + dy); time.sleep(0.35)
    r = hunt.find_ring(screencap())
    print(dx, dy, r)
    if r is not None:
        pts.append((dx, dy, r[0], r[1]))
t.up(450, 1000); t.close()
P = np.array(pts)
print("x fit", np.polyfit(P[:, 0], P[:, 2], 1), "y fit", np.polyfit(P[:, 1], P[:, 3], 1))


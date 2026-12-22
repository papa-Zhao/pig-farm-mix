"""用觀察模式錄的豬動作(debug\\watch.pkl)離線模擬預測:
在每個時間點用前 FIT 秒資料預測 H 秒後的位置,和實際比較,找出什麼條件下預測最準。"""
import pickle, sys, collections
import numpy as np

H = float(__import__("os").environ.get("SIM_H", "0.53"))          # 決定丟到落地的時間(SETTLE + FLIGHT)
FIT = 0.4
OK_X, OK_Y = 60, 35   # 大約的捕捉範圍(半寬/半高)

rec = pickle.load(open(sys.argv[1] if len(sys.argv) > 1 else "debug/watch.pkl", "rb"))
# 去掉重複的畫面
frames, last = [], -1
for t, singles, allp, trees in rec:
    if t > last + 1e-6:
        frames.append((t, [np.array(s) for s in singles], [np.array(a) for a in allp]))
        last = t
print("畫面數", len(frames), "秒數", frames[-1][0] - frames[0][0])

# 連成軌跡(只用單隻豬,和上一格距離 < 45 且間隔 < 0.15 秒)
tracks, active = [], []
for t, singles, _ in frames:
    used, nxt = set(), []
    for tr in active:
        if t - tr[-1][0] > 0.15:
            tracks.append(tr); continue
        cand = [(np.linalg.norm(s - tr[-1][1]), i) for i, s in enumerate(singles) if i not in used]
        if cand and min(cand)[0] < 45:
            d, i = min(cand); used.add(i); tr.append((t, singles[i])); nxt.append(tr)
        else:
            tracks.append(tr)
    for i, s in enumerate(singles):
        if i not in used:
            nxt.append([(t, s)])
    active = nxt
tracks += active
tracks = [tr for tr in tracks if tr[-1][0] - tr[0][0] > FIT + H + 0.3]
print("可用軌跡", len(tracks), "總秒數", round(sum(tr[-1][0] - tr[0][0] for tr in tracks), 1))


def fit(pts):
    T = np.array([p[0] for p in pts]); P = np.array([p[1] for p in pts])
    A = np.vstack([T - T[-1], np.ones(len(T))]).T
    coef, *_ = np.linalg.lstsq(A, P, rcond=None)
    resid = np.sqrt(np.mean(np.sum((A @ coef - P) ** 2, axis=1)))
    return coef[0], coef[1], resid   # vel, pos at T[-1], resid


samples = []
for tr in tracks:
    T = np.array([p[0] for p in tr]); P = np.array([p[1] for p in tr])
    for j in range(len(tr)):
        t = T[j]
        if t - T[0] < 1.5 or t + H > T[-1]:
            continue
        win = [p for p in tr if t - FIT <= p[0] <= t]
        if len(win) < 5:
            continue
        vel, p0, resid = fit(win)
        # 已經直走多久:往回延伸視窗直到殘差變大
        age = 0
        for back in np.arange(FIT, 2.5, 0.05):
            w2 = [p for p in tr if t - back <= p[0] <= t]
            if w2[0][0] > t - back + 0.06:
                break
            if fit(w2)[2] > 6:
                break
            age = back
        k = np.searchsorted(T, t + H)
        actual = P[min(k, len(P) - 1)]
        pred = p0 + vel * H
        err = actual - pred
        samples.append(dict(t=t, speed=np.linalg.norm(vel), resid=resid, age=age, err=err, p0=p0, vel=vel,
                            hit=abs(err[0]) < OK_X and abs(err[1]) < OK_Y,
                            hit0=abs(actual[0] - p0[0]) < OK_X and abs(actual[1] - p0[1]) < OK_Y))
print("樣本", len(samples), "整體預測命中", f"{np.mean([s['hit'] for s in samples]):.0%}",
      "瞄現在位置命中", f"{np.mean([s['hit0'] for s in samples]):.0%}")


def show(name, key):
    c = collections.defaultdict(list)
    for s in samples:
        c[key(s)].append(s["hit"])
    print(name, "  ".join(f"{k}:{np.mean(v):.0%}(n{len(v)})" for k, v in sorted(c.items())))


show("殘差", lambda s: min(int(s["resid"]), 12))
good = [s for s in samples if s["resid"] < 6 and s["speed"] < 250]
c = collections.defaultdict(list)
for s in good:
    c[round(min(s["age"], 1.5) * 20) / 20].append(s["hit"])
win = [s for s in samples if s["resid"] < 6 and 0.45 <= s["age"] <= 0.72]
c2 = collections.defaultdict(list)
for s in win:
    c2[int(min(s["speed"], 399) // 50 * 50)].append(s["hit"])
print(f"(直走0.45~0.72) 命中 {np.mean([s['hit'] for s in win]):.0%} n{len(win)}  依速度",
      "  ".join(f"{k}:{np.mean(v):.0%}(n{len(v)})" for k, v in sorted(c2.items())))
AREA = (118, 695, 800, 1183)


def edge_time(s):
    """照目前速度,幾秒後會碰到 PIG_AREA 邊緣"""
    best = 9.0
    for ax in (0, 1):
        v = s["vel"][ax]
        lo, hi = AREA[ax], AREA[ax + 2]
        if v > 1:
            best = min(best, (hi - s["p0"][ax]) / v)
        elif v < -1:
            best = min(best, (lo - s["p0"][ax]) / v)
    return best


for name, key in [("碰邊秒數", lambda s: min(round(edge_time(s), 1) // 0.3 * 0.3, 1.8)),
                  ("殘差", lambda s: int(s["resid"])),
                  ("方向", lambda s: "左右" if abs(s["vel"][0]) > 2 * abs(s["vel"][1]) else
                   "上下" if abs(s["vel"][1]) > 2 * abs(s["vel"][0]) else "斜"),
                  ("y", lambda s: int(s["p0"][1] // 100 * 100))]:
    c3 = collections.defaultdict(list)
    for s in win:
        if s["speed"] >= 50:
            c3[key(s)].append(s["hit"])
    print("(窗內)", name, "  ".join(f"{k}:{np.mean(v):.0%}(n{len(v)})" for k, v in sorted(c3.items())))
for lim in (0.7, 0.8, 0.9, 1.0):
    w2 = [s for s in win if s["speed"] >= 50 and edge_time(s) >= lim]
    print(f"(窗內+碰邊>={lim}) 命中 {np.mean([s['hit'] for s in w2]):.0%} n{len(w2)}",
          " 方向", {d: f"{np.mean([s['hit'] for s in w2 if (('左右' if abs(s['vel'][0]) > 2 * abs(s['vel'][1]) else '上下' if abs(s['vel'][1]) > 2 * abs(s['vel'][0]) else '斜') == d)]):.0%}" for d in ("左右", "上下", "斜")},
          " y", {y: f"{np.mean([s['hit'] for s in w2 if int(s['p0'][1] // 100 * 100) == y]):.0%}" for y in (700, 800, 900, 1000, 1100)})
print("(殘差<6) 直走秒數細分", "  ".join(f"{k:.2f}:{np.mean(v):.0%}(n{len(v)})" for k, v in sorted(c.items())))
show("直走秒數", lambda s: round(min(s["age"], 2.0), 1))
show("速度", lambda s: int(min(s["speed"], 399) // 50 * 50))
show("y位置", lambda s: int(s["p0"][1] // 100 * 100))
show("x位置", lambda s: int(s["p0"][0] // 100 * 100))

"""模擬「被迫丟」:在任一時刻,用 hunt.py 的函式算出每隻豬的狀態,比較幾種瞄法的命中率。
用法: python sim_forced.py watch1.pkl [watch2.pkl ...]
輸出每種狀況(直走秒數 x 碰邊秒數 x 是否停住)下各瞄法的命中率,以及建議的命中機率表。"""
import pickle, sys, collections, json
import numpy as np
import hunt

H = hunt.SETTLE + hunt.FLIGHT
# 實測捕捉範圍(豬落地位置 - 瞄準點,瞄準點已含 AIM_DY):左右約 ±90,上 -50 下 +60;保守一點用 ±75、-40~+50
OK_X, OK_Y0, OK_Y1 = 75, -40, 50
METHODS = {"w.4": (0.4, 1.0), "w.4k.75": (0.4, 0.75), "now": (0.4, 0.0), "w.15": (0.15, 1.0),
           "w.2": (0.2, 1.0), "w.25": (0.25, 1.0), "w.3": (0.3, 1.0), "w.2k.75": (0.2, 0.75), "adapt": (None, 1.0),
           "policy": (-1, 1.0)}


def load(path):
    rec = pickle.load(open(path, "rb"))
    frames, last = [], -1
    for t, singles, allp, trees in rec:
        if t > last + 1e-6:
            frames.append((t, [np.array(s) for s in singles], trees))
            last = t
    return frames


def build_tracks(frames):
    tracks, active = [], []
    for t, singles, trees in frames:
        used, nxt = set(), []
        for tr in active:
            gap = t - tr[-1][0]
            if gap > 0.4:   # 觀察模式每段之間有短暫空檔,0.4 秒內都接得起來
                tracks.append(tr); continue
            cand = [(np.linalg.norm(s - tr[-1][1]), i) for i, s in enumerate(singles) if i not in used]
            if cand and min(cand)[0] < 30 + 300 * gap:
                d, i = min(cand); used.add(i); tr.append((t, singles[i], trees)); nxt.append(tr)
            else:
                tracks.append(tr)
        for i, s in enumerate(singles):
            if i not in used:
                nxt.append([(t, s, trees)])
        active = nxt
    return [tr for tr in tracks + active if tr[-1][0] - tr[0][0] > 1.0]


def bucket_age(a, seen):
    if not seen:
        return "未見轉彎"
    for lim, name in ((0.2, "0~.2"), (0.45, ".2~.45"), (0.8, ".45~.8"), (1.2, ".8~1.2")):
        if a < lim:
            return name
    return ">1.2"


def bucket_edge(e):
    return "<.5" if e < 0.5 else ".5~.8" if e < 0.8 else ">.8"


samples = []
for path in sys.argv[1:]:
    for tr in build_tracks(load(path)):
        T = np.array([x[0] for x in tr]); P = np.array([x[1] for x in tr])
        for j in range(5, len(tr), 2):
            t = T[j]
            if t + H > T[-1]:
                break
            k = np.searchsorted(T, t + H)
            actual = P[min(k, len(P) - 1)]
            long_hist = [(T[i], P[i]) for i in range(j + 1) if t - T[i] <= 2.5]
            short = [x for x in long_hist if t - x[0] <= hunt.FIT_WINDOW]
            if len(short) < 3:
                continue
            _, vel, resid = hunt.predict(short, t)
            speed = float(np.linalg.norm(vel))
            age = hunt.straight_age(long_hist)
            seen = age <= long_hist[-1][0] - long_hist[0][0] - hunt.SEEN_TURN
            edge = hunt.edge_time(P[j], vel, tr[j][2]) if speed > 0 else 9.0
            res = {}
            for m, (win, kk) in METHODS.items():
                if win == -1:     # hunt.py 用的方法:剛轉彎只用最近 0.2 秒,其他用 0.4 秒
                    win = hunt.fit_window_for(age, seen)
                elif win is None:   # 自適應:只用這段直走開始後的資料
                    win = min(max(age, 0.15), hunt.FIT_WINDOW) if seen else hunt.FIT_WINDOW
                hh = [x for x in long_hist if t - x[0] <= win]
                if len(hh) < 3:
                    hh = short
                p0, v, _ = hunt.predict(hh, t)
                aim = p0 + v * H * kk
                dy = actual[1] - aim[1]
                res[m] = abs(actual[0] - aim[0]) < OK_X and OK_Y0 < dy < OK_Y1
            samples.append(dict(age=bucket_age(age, seen), edge=bucket_edge(edge), still=speed < hunt.MIN_SPEED,
                                fast=speed >= hunt.MAX_SPEED, resid=resid, res=res))
print("樣本", len(samples))

table = {}
groups = collections.defaultdict(list)
for s in samples:
    groups[(s["age"], s["edge"], "停" if s["still"] else "走")].append(s)
print(f"{'直走':>8} {'碰邊':>6} 動 {'n':>4} " + " ".join(f"{m:>6}" for m in METHODS))
for key in sorted(groups):
    g = groups[key]
    rates = {m: np.mean([s["res"][m] for s in g]) for m in METHODS}
    best = max(rates, key=rates.get)
    # 存 hunt.py 實際用的方法(policy)的命中率;樣本少的用保守值往 0.5 拉
    n = len(g)
    table["|".join(key)] = round(float((rates["policy"] * n + 0.5 * 5) / (n + 5)), 3)
    print(f"{key[0]:>8} {key[1]:>6} {key[2]} {len(g):4} " + " ".join(f"{rates[m]:6.0%}" for m in METHODS) + f"  最佳 {best}")
json.dump(table, open("hit_table.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("已存 hit_table.json")

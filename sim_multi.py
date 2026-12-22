"""被迫丟的新瞄法:把「每隻豬落地時可能在哪」做成經驗分布,挑「任何一隻豬落在繩圈裡」機率最高的瞄準點。
用法: python sim_multi.py logs\\watch1.pkl logs\\watch2.pkl
用一份資料建分布、另一份測試(交叉驗證),比較舊瞄法(挑一隻、瞄牠的預測位置)和新瞄法。"""
import pickle, sys, collections, json
import numpy as np
import hunt

H = hunt.SETTLE + hunt.FLIGHT
ZX, ZY0, ZY1 = 75, -40, 50      # 豬 - 瞄準點 在這範圍內 = 套到(實測)


def load_full(path):
    rec = pickle.load(open(path, "rb"))
    out, last = [], -1
    for t, singles, allp, trees in rec:
        if t > last + 1e-6:
            out.append((t, [np.array(s) for s in singles], [np.array(a) for a in allp]))
            last = t
    return out


def build_tracks(frames):
    tracks, active = [], []
    for t, singles, _ in frames:
        used, nxt = set(), []
        for tr in active:
            gap = t - tr[-1][0]
            if gap > 0.4:
                tracks.append(tr); continue
            cand = [(np.linalg.norm(s - tr[-1][1]), i) for i, s in enumerate(singles) if i not in used]
            if cand and min(cand)[0] < 30 + 300 * gap:
                d, i = min(cand); used.add(i); tr.append((t, singles[i])); nxt.append(tr)
            else:
                tracks.append(tr)
        for i, s in enumerate(singles):
            if i not in used:
                nxt.append([(t, s)])
        active = nxt
    return [tr for tr in tracks + active if len(tr) > 5]


def state(hist_T, hist_P, j):
    """在第 j 格時這隻豬的狀態與預測。"""
    t = hist_T[j]
    long_hist = [(hist_T[i], hist_P[i]) for i in range(j + 1) if t - hist_T[i] <= 2.5]
    short = [x for x in long_hist if t - x[0] <= hunt.FIT_WINDOW]
    if len(short) < 3:
        return None
    _, vel, resid = hunt.predict(short, t)
    age = hunt.straight_age(long_hist)
    seen = age <= long_hist[-1][0] - long_hist[0][0] - hunt.SEEN_TURN
    win = hunt.fit_window_for(age, seen)
    hh = [x for x in long_hist if t - x[0] <= win]
    if len(hh) < 3:
        hh = short
    p0, v, _ = hunt.predict(hh, t)
    pred = p0 + v * H
    speed = float(np.linalg.norm(v))
    edge = hunt.edge_time(hist_P[j], v, []) if speed > 0 else 9.0
    return dict(pos=hist_P[j], pred=pred, v=v, speed=speed, age=age, seen=seen, edge=edge, resid=resid)


def bucket(s):
    if not s["seen"]:
        a = "u"
    else:
        a = next((n for lim, n in ((0.2, "a0"), (0.45, "a1"), (0.8, "a2"), (1.2, "a3")) if s["age"] < lim), "a4")
    e = "e0" if s["edge"] < 0.5 else "e1" if s["edge"] < 0.8 else "e2"
    m = "still" if s["speed"] < hunt.MIN_SPEED else ("fast" if s["speed"] >= 200 else "walk")
    return f"{a}|{e}|{m}"


def frame_of(v):
    """速度方向的座標軸(沿著走、垂直)。停住的豬用一般 x/y。"""
    n = np.linalg.norm(v)
    if n < hunt.MIN_SPEED:
        return np.array([1.0, 0.0]), np.array([0.0, 1.0])
    u = v / n
    return u, np.array([-u[1], u[0]])


def collect(frames):
    """每個時刻每隻豬:狀態 + 落地時真正位置相對預測點的偏差(沿走向座標)。也回傳每個時刻的全部豬,給評估用。"""
    tracks = build_tracks(frames)
    T_all = np.array([f[0] for f in frames])
    per_time = collections.defaultdict(list)
    samples = collections.defaultdict(list)
    for tr in tracks:
        T = np.array([x[0] for x in tr]); P = np.array([x[1] for x in tr])
        for j in range(5, len(tr), 2):
            t = T[j]
            if t + H > T[-1]:
                break
            s = state(T, P, j)
            if s is None:
                continue
            k = np.searchsorted(T, t + H)
            actual = P[min(k, len(P) - 1)]
            u, w = frame_of(s["v"])
            d = actual - s["pred"]
            samples[bucket(s)].append((float(d @ u), float(d @ w)))
            per_time[round(t / 0.5)].append((t, s, actual))
    return {k: np.array(v) for k, v in samples.items()}, per_time, T_all


def any_pig_at(frames, T_all, t):
    k = min(np.searchsorted(T_all, t), len(frames) - 1)
    return frames[k][2]


def p_catch(s, aim, clouds):
    """這隻豬落在以 aim 為中心的繩圈裡的機率(用經驗分布)。"""
    c = clouds.get(bucket(s))
    if c is None or len(c) < 15:
        return 0.0
    u, w = frame_of(s["v"])
    pts = s["pred"] + np.outer(c[:, 0], u) + np.outer(c[:, 1], w)
    d = pts - aim
    return float(np.mean((np.abs(d[:, 0]) < ZX) & (d[:, 1] > ZY0) & (d[:, 1] < ZY1)))


def candidates(states):
    out = []
    for s in states:
        for k in (0.0, 0.5, 0.75, 1.0, 1.15):
            out.append(s["pos"] + (s["pred"] - s["pos"]) * k)
    for a in states:      # 兩隻之間(豬群)
        for b in states:
            if a is not b and np.linalg.norm(a["pred"] - b["pred"]) < 160:
                out.append((a["pred"] + b["pred"]) / 2)
    return out


def best_aim(states, clouds):
    best = (-1, None)
    for c in candidates(states):
        # 任何一隻套到的機率(假設各自獨立)
        miss = 1.0
        for s in states:
            miss *= 1 - p_catch(s, c, clouds)
        best = max(best, (1 - miss, tuple(c)), key=lambda x: x[0])
    return best


def single_best(states, clouds):
    """舊瞄法的近似:挑一隻預估機率最高的豬,瞄牠的預測位置。"""
    best = (-1, None)
    for s in states:
        p = p_catch(s, s["pred"], clouds)
        best = max(best, (p, tuple(s["pred"])), key=lambda x: x[0])
    return best


def caught(frames, T_all, t, aim):
    pigs = any_pig_at(frames, T_all, t + H)
    aim = np.array(aim)
    return any(abs(p[0] - aim[0]) < ZX and ZY0 < p[1] - aim[1] < ZY1 for p in pigs)


def evaluate(train, test):
    clouds = train[0]
    _, per_time, T_all = test[0], test[1], test[2]
    frames = test[3]
    res = collections.defaultdict(lambda: [0, 0, 0, 0])   # 舊命中, 新命中, n, 新預估和
    for key, items in per_time.items():
        # 同一時刻(0.5 秒格)只取最早的時間點,所有那時看得到的豬
        t0 = min(x[0] for x in items)
        states = [s for (t, s, _) in items if abs(t - t0) < 0.04]
        if not states:
            continue
        p_old, a_old = single_best(states, clouds)
        p_new, a_new = best_aim(states, clouds)
        # 依「舊瞄法預估機率」分組:低的就是會被迫丟的情況
        g = "舊>=.95" if p_old >= 0.95 else "舊.85-.95" if p_old >= 0.85 else "舊.7-.85" if p_old >= 0.7 else "舊<.7"
        r = res[g]
        r[0] += caught(frames, T_all, t0, a_old)
        r[1] += caught(frames, T_all, t0, a_new)
        r[2] += 1
        r[3] += p_new
    for g in sorted(res):
        o, n_, cnt, pn = res[g]
        print(f"  {g:10} n {cnt:4}  舊瞄法 {o / cnt:6.1%}  新瞄法 {n_ / cnt:6.1%}  (新瞄法預估 {pn / cnt:6.1%})")


if __name__ == "__main__":
    sets = []
    for path in sys.argv[1:]:
        fr = load_full(path)
        clouds, per_time, T_all = collect(fr)
        sets.append((clouds, per_time, T_all, fr))
        print(path, "分布樣本", sum(len(v) for v in clouds.values()))
    for i in range(len(sets)):
        for j in range(len(sets)):
            if i != j:
                print(f"用 {sys.argv[1 + i]} 建分布,測 {sys.argv[1 + j]}:")
                evaluate(sets[i], sets[j])


def export(paths, out="clouds.json", per=400):
    """把所有觀察資料的分布存成 clouds.json 給 hunt.py 用(每類最多 per 個樣本)。"""
    allc = collections.defaultdict(list)
    for p in paths:
        c, _, _ = collect(load_full(p))
        for k, v in c.items():
            allc[k] += v.tolist()
    rng = np.random.default_rng(0)
    res = {}
    for k, v in allc.items():
        v = np.array(v)
        if len(v) > per:
            v = v[rng.choice(len(v), per, replace=False)]
        res[k] = np.round(v, 1).tolist()
    json.dump(res, open(out, "w", encoding="utf-8"))
    print("已存", out, {k: len(v) for k, v in res.items()})

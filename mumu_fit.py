"""從 logs/mumu_throws.jsonl 分析:判定時刻 τ 時,被瞄的豬(和最近的豬)相對瞄準點的位置。"""
import json, sys
import numpy as np

S = 2.8125
recs = [json.loads(l) for l in open("logs/mumu_throws.jsonl", encoding="utf-8")]


def pos_at(rec, j, tau):
    A = rec.get("after") or []
    ts = np.array([a[0] for a in A])
    if len(ts) < 2 or tau < ts[0] or tau > ts[-1]:
        return None
    P = np.array([a[1 + j] for a in A], float)
    return np.array([np.interp(tau, ts, P[:, 0]), np.interp(tau, ts, P[:, 1])])


def scr(g, cfg):
    return np.array([S * g[0], 1600 - S * g[1]])


taus = [float(x) for x in sys.argv[1:]] or [0.35, 0.4, 0.46, 0.5, 0.55, 0.6]
for tau in taus:
    print(f"--- tau {tau}")
    for r in recs:
        aim = np.array(r["aim"])
        n = len(r["after"][0]) - 1 if r.get("after") else 0
        best = None
        for j in range(n):
            g = pos_at(r, j, tau)
            if g is None:
                continue
            d = scr(g, r["cfg"]) - aim
            if best is None or np.hypot(*d) < np.hypot(*best[1]):
                best = (j, d)
        tgt = pos_at(r, r["pig"], tau)
        dt = None if tgt is None else (scr(tgt, r["cfg"]) - aim).round(0).tolist()
        print(f"  {'HIT ' if r['hit'] else 'miss'} streak{r['streak']} left{r['left']} sp{r['speed']} target d={dt}  nearest pig{best[0] if best else None} d={None if best is None else best[1].round(0).tolist()}")

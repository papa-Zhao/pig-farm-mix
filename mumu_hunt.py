r"""養豬場MIX 狩獵練習場 自動狩獵 — MuMu 記憶體版(只讀記憶體,測試帳號用)

原理:每隻豬每 1.4 秒換一段 MoveTo(等速直線)。從記憶體高速讀豬的位置 → 找出這段從何時開始
→ 只在「落地前不會換段」時丟,瞄準這段直線上落地那一刻的位置。
用法: python mumu_hunt.py [--target 50] [--throws N]
到達目標連續數就停止,不按任何按鈕。按 q 停止。
"""
import argparse, json, msvcrt, os, time
import numpy as np
import hunt
from hunt import Vision, find_trees, near_tree
from mumu_dev import Touch, Stream, screencap, PigFinder, node_pos, valid_pos, SEG
import cv2
from mumu_mem import pid, IS_BLUE, DEV

HERE = os.path.dirname(os.path.abspath(__file__))
SUFFIX = "" if IS_BLUE else "_money"     # 賺錢號(MUMU_DEV=127.0.0.1:16416)用自己的紀錄檔
LOG = os.path.join(HERE, "logs", f"mumu_hunt{SUFFIX}.log")
REC = os.path.join(HERE, "logs", f"mumu_throws{SUFFIX}.jsonl")
LOCK = os.path.join(HERE, "busy.lock")   # 每小時 AI 巡場使用遊戲的記號
CAL = os.path.join(HERE, "mumu_calib.json")

S = 2.8125                # 遊戲座標 → 螢幕 px
PRESS_AT = (450, 1000)
RING_HOME = (450, 800)
RING_GAIN = 6.0
RING_LIMIT = (115, 570, 785, 1295)
# 以下可由 mumu_calib.json 覆蓋(mumu_fit.py 從丟繩紀錄算出)
CFG = dict(FLIGHT=0.65,   # 送出放開指令 → 遊戲判定的時刻(繩子 0.46 秒落地,實測判定約 0.65 秒;套到的豬 0.76 秒停住)
           OX=0.0, OY=0.0,  # 圈圈要對準的點 = 豬 Node 位置換算的螢幕座標 + (OX, OY)
           MARGIN=0.2,      # 判定時刻離換段至少要這麼遠
           MAX_SPEED=70,    # 遊戲座標/秒;比這快的豬先不丟
           PATIENCE=5.0)    # 等超過這麼多秒就不挑速度
if os.path.exists(CAL):
    CFG.update(json.load(open(CAL, encoding="utf-8")))


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def to_screen(xy):
    return np.array([S * xy[0] + CFG["OX"], 1600 - S * xy[1] + CFG["OY"]])


def ring_to_finger(target):
    lx0, ly0, lx1, ly1 = RING_LIMIT
    rx, ry = np.clip(target[0], lx0, lx1), np.clip(target[1], ly0, ly1)
    return (PRESS_AT[0] + (rx - RING_HOME[0]) / RING_GAIN, PRESS_AT[1] + (ry - RING_HOME[1]) / RING_GAIN)


def reachable(pt):
    lx0, ly0, lx1, ly1 = RING_LIMIT
    return lx0 <= pt[0] <= lx1 and ly0 <= pt[1] <= ly1


def tree_mask(img):
    """樹葉(hunt.find_trees)+ 樹幹(粗的深棕色;豬的輪廓線很細,開運算會去掉)。座標從 y=540 起。"""
    trees = find_trees(img)
    hsv = cv2.cvtColor(img[540:1290], cv2.COLOR_BGR2HSV)
    trunk = cv2.inRange(hsv, (0, 90, 50), (25, 255, 150))
    trunk = cv2.morphologyEx(trunk, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8)) > 0
    trunk[1250 - 540:] = False      # 最下面是繩子(也是棕色)
    m = trunk if trees.mask is None else (trees.mask | trunk)
    trees.mask = m if m.any() else None
    return trees


def ring_on_tree(aim, trees):
    """整個繩圈(約寬 240、高 90)範圍內有任何樹葉 → 不丟(實測:繩圈邊緣碰到樹葉就套不到)。"""
    m = getattr(trees, "mask", None)
    return m is not None and hunt.leaf_near(aim, m, 140, 65)


# ---------- 換段相位估計 ----------
def spline_cost(t, P, knots):
    """以 knots 為節點的連續折線擬合 P(t),回傳殘差平方和。"""
    k = knots[(knots > t[0] - SEG) & (knots < t[-1] + SEG)]
    if len(k) < 2:
        return 0.0
    B = np.zeros((len(t), len(k)))
    for i in range(len(k)):
        if i > 0:
            m = (t >= k[i - 1]) & (t <= k[i]); B[m, i] = (t[m] - k[i - 1]) / (k[i] - k[i - 1])
        if i < len(k) - 1:
            m = (t >= k[i]) & (t < k[i + 1]); B[m, i] = (k[i + 1] - t[m]) / (k[i + 1] - k[i])
    coef, res, *_ = np.linalg.lstsq(B, P, rcond=None)
    r = P - B @ coef
    return float((r ** 2).sum())


def phase_costs(t, P):
    """每個候選相位(0~1.4 秒,每 10ms)的擬合誤差。相位 φ = 換段時間 mod 1.4(以 t[0] 為基準)。"""
    phis = np.arange(0, SEG, 0.01)
    base = t[0]
    out = np.zeros(len(phis))
    for i, ph in enumerate(phis):
        knots = base + ph + SEG * np.arange(-2, int((t[-1] - base) / SEG) + 3)
        out[i] = spline_cost(t, P, knots)
    return phis, out


def analyze(T, P, now):
    """每隻豬:最近一次換段時間 b、本段速度 v、now 時位置。回傳 list[dict] 或 None。"""
    n = P.shape[1]
    per, costs = [], []
    for j in range(n):
        ok = np.isfinite(P[:, j]).all(1) & (P[:, j, 0] > -50) & (P[:, j, 0] < 400)
        t, Pj = T[ok], P[ok, j]
        if len(t) < 20 or np.ptp(Pj, axis=0).max() < 0.01:   # 整段完全沒動 = 不是場上的豬
            per.append(None); costs.append(None); continue
        phis, c = phase_costs(t, Pj)
        per.append((t, Pj)); costs.append(c)
    valid = [c for c in costs if c is not None]
    if not valid:
        return None
    glob = np.sum([c / (np.median(c) + 1e-6) for c in valid], axis=0)
    out = []
    for j in range(n):
        if per[j] is None:
            out.append(None); continue
        t, Pj = per[j]
        c = costs[j]
        # 這隻自己的轉彎清楚 → 用自己的相位;否則用全體的
        if np.median(c) > 20 * (c.min() + 0.5) and c.min() < 2.0 * len(t) * 0.5:
            ph = np.arange(0, SEG, 0.01)[np.argmin(c)]; src = "own"
        else:
            ph = np.arange(0, SEG, 0.01)[np.argmin(glob)]; src = "glob"
        b = t[0] + ph + SEG * np.floor((now - t[0] - ph) / SEG)
        m = t > b + 0.02
        if m.sum() < 5:
            out.append(dict(b=b, src=src, v=None, pos=Pj[-1], t_last=t[-1])); continue
        cx = np.polyfit(t[m], Pj[m, 0], 1); cy = np.polyfit(t[m], Pj[m, 1], 1)
        resid = float(np.sqrt(np.mean((np.polyval(cx, t[m]) - Pj[m, 0]) ** 2 + (np.polyval(cy, t[m]) - Pj[m, 1]) ** 2)))
        out.append(dict(b=b, src=src, v=np.array([cx[0], cy[0]]), cx=cx, cy=cy, resid=resid,
                        pos=Pj[-1], t_last=t[-1], n=int(m.sum())))
    return out


# 依計時器剩餘秒數放寬條件: (剩幾秒以上, 橫向最快 px/s, 縱向最快 px/s, 避樹範圍 rx, ry)
# 判定範圍約 左右 ±80、上下 ±35 px,判定時間有 ~0.1 秒的不確定 → 縱向速度要更嚴
# 實測:計時器歸零自動丟、或 3 次用完,都不會讓連續數歸零 → 永遠不放寬,寧可讓時間跑完
LEVELS = [(-99, 200, 90, 150, 70)]


def choose(states, now, trees, rem=10.0):
    """挑一隻:判定時刻在本段內、預測點能瞄到、不在樹附近、速度夠慢。回傳 (豬編號, 遊戲座標預測點, 螢幕瞄準點, 資訊)。"""
    t_judge = now + CFG["FLIGHT"]
    _, mvx, mvy, rx, ry = next(l for l in LEVELS if rem >= l[0])
    m = getattr(trees, "mask", None)
    best = None
    for j, s in enumerate(states):
        if s is None or s["v"] is None:
            continue
        left = s["b"] + SEG - t_judge
        if left < CFG["MARGIN"] or s["resid"] > 1.5 or now - s["b"] < 0.25:
            continue
        g = np.array([np.polyval(s["cx"], t_judge), np.polyval(s["cy"], t_judge)])
        aim = to_screen(g)
        if not reachable(aim) or (m is not None and hunt.leaf_near(aim, m, rx, ry)):
            continue
        vx, vy = abs(s["v"][0]) * S, abs(s["v"][1]) * S
        if vx > mvx or vy > mvy:
            continue
        speed = float(np.hypot(*s["v"]))
        score = left / 2 - max(vx / 250, vy / 110)     # 相對判定範圍的速度越小越好
        if best is None or score > best[0]:
            best = (score, j, g, aim, dict(left=round(left, 3), speed=round(speed, 1), resid=round(s["resid"], 2),
                                           src=s["src"], since=round(now - s["b"], 3)))
    return best[1:] if best else None


class Hunter:
    def __init__(self, args):
        self.args = args
        self.vis = Vision()
        self.touch = Touch()
        self.p = pid()
        self.finder = PigFinder(self.p)
        self.rounds = 0
        self.caught = {}      # 套到的豬 Node → 之後靜止的位置(位置又變了 = 位址被新豬重用)
        self.nodes, self.stream = [], None
        self.trees = []

    def ensure_nodes(self):
        """每次進到遊戲畫面:用 vptr 找場上的豬(很快);名單變了就重開串流。"""
        self.rounds += 1
        nodes = self.finder.find(full=self.rounds % 15 == 0)
        for n in list(self.caught):
            pos = node_pos(self.p, n)
            t_c, old = self.caught[n]
            if time.time() - t_c < 6 or old is None:
                self.caught[n] = (t_c, pos)          # 剛套到:還在被拖走,一直更新靜止位置
            elif pos != old:
                del self.caught[n]                   # 位置又變了 = 位址被新豬重用
        nodes = [n for n in nodes if n not in self.caught]
        mv = self.finder.moving(nodes)
        for _ in range(4):          # 剛開局豬可能還沒開始走:先快速重試
            if mv:
                break
            nodes = [n for n in self.finder.find() if n not in self.caught]
            mv = self.finder.moving(nodes)
        if not mv:
            # 找到的都沒在動(可能是剛被套走的豬)→ 全掃 + 重新學 vptr
            self.finder.learn()
            nodes = [n for n in self.finder.find(full=True) if n not in self.caught]
            mv = self.finder.moving(nodes)
        nodes = mv
        if nodes != self.nodes or self.stream is None:
            if self.stream:
                self.stream.close()
            self.nodes = nodes
            self.stream = Stream(self.p, nodes) if nodes else None
            log(f"場上豬 {len(nodes)} 隻")
            time.sleep(0.3)
    def throw(self, streak, timer=None, t_img=None):
        """在遊戲中:等安全時機 → 丟。回傳紀錄或 None。"""
        t0 = time.time()
        # 計時器(畫面讀的,截圖本身約有 0.3 秒延遲);讀不到就當 10 秒
        deadline = (t_img or t0) + (timer if timer is not None else 10.0) - 0.3
        t_dbg = 0
        while time.time() < deadline - 0.8:
            T, P = self.stream.history(3.0)
            if T is None or len(T) < 40 or T[-1] - T[0] < 1.6:
                if time.time() - t0 > 3 and (T is None or time.time() - T[-1] > 1.0):
                    log("記憶體串流沒資料,重開"); self.stream.close(); self.stream = None
                    return None
                time.sleep(0.05); continue
            if time.time() - T[-1] > 0.3:     # 豬沒在動(跳出視窗) → 交回主迴圈
                return None
            now = time.time()
            states = analyze(T, P, now)
            if not states:
                time.sleep(0.05); continue
            now = time.time()
            pick = choose(states, now, self.trees, deadline - now)
            if pick is None:
                if now - t_dbg > 1.5:
                    t_dbg = now
                    log("等待: " + "; ".join(
                        "無" if s is None else f"since {now - s['b']:.2f} {s['src']} " + (
                            "v?" if s["v"] is None else f"v {np.hypot(*s['v']):.0f} res {s['resid']:.2f} 位置 {to_screen(s['pos']).round(0).tolist()}")
                        for s in states) + f"  樹 {len(self.trees)}")
                time.sleep(0.02); continue
            j, g, aim, info = pick
            fx, fy = ring_to_finger(aim)
            cmd = " ; ".join([self.touch.down_cmd(*PRESS_AT), self.touch.move_cmd(fx, fy), self.touch.up_cmd(fx, fy)])
            t_send = time.time()
            # 重新以送出時間計算判定時刻的預測(analyze 到送出之間有一點時間)
            self.touch.send(cmd)
            s = states[j]
            t_judge = t_send + CFG["FLIGHT"]
            g = np.array([np.polyval(s["cx"], t_judge), np.polyval(s["cy"], t_judge)])
            rec = dict(time=time.strftime("%H:%M:%S"), streak=streak, pig=j, t_send=t_send, aim=aim.tolist(),
                       finger=[fx, fy], pred=g.tolist(), cfg=dict(CFG), **info)
            self.n_throw = getattr(self, "n_throw", 0) + 1
            time.sleep(max(0, t_send + 0.45 - time.time()))
            shot = screencap()
            rec["shot"] = time.strftime("debug/mumu_%H%M%S.png")
            hunt.imwrite(os.path.join(HERE, rec["shot"]), shot)
            log(f"丟繩:豬{j} 剩 {info['left']}s 速度 {info['speed']} 相位 {info['src']}  瞄 ({aim[0]:.0f},{aim[1]:.0f})")
            # 收集放開後 1 秒的豬位置(校正 FLIGHT / OX / OY 用)
            time.sleep(max(0, t_send + 1.0 - time.time()))
            T2, P2 = self.stream.history(1.5)
            if T2 is not None:
                m = T2 >= t_send - 0.1
                rec["after"] = [[round(float(tt - t_send), 3)] + [[round(float(v), 2) for v in P2[k, jj]] for jj in range(P2.shape[1])]
                                for k, tt in zip(np.nonzero(m)[0], T2[m])]
            return rec
        return None

    def run(self):
        a = self.args
        throws = hits = 0
        best = 0
        last_streak = None
        log(f"MuMu 記憶體版開始({DEV}),目標連續 {a.target} 頭。設定 {CFG}")
        try:
            while True:
                if msvcrt.kbhit() and msvcrt.getwch().lower() == "q":
                    log("手動停止"); break
                if a.throws and throws >= a.throws:
                    log("達到丟繩次數上限"); break
                # 每小時 AI 巡場建立 busy.lock:這一丟已經結束,馬上停止、不再碰遊戲(巡場會等 15 秒才開始)
                if IS_BLUE and os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < 30 * 60:
                    log("每小時巡場開始(busy.lock),停止狩獵,不再碰遊戲"); break
                t_img = time.time()
                img = screencap()
                streak = self.vis.streak(img)
                if streak is not None and streak != last_streak:
                    if last_streak is not None:
                        log(f"連續 {streak} 頭" if streak > last_streak else f"歸零(剛才連續 {last_streak})")
                    last_streak = streak; best = max(best, streak)
                    if streak >= a.target:
                        log(f"已達成連續 {a.target} 頭!停止,不按任何按鈕。"); break
                if not self.vis.in_game(img):
                    for name in ("btn_yes", "btn_start", "btn_ok"):
                        pos = self.vis.find(img, name)
                        if pos:
                            time.sleep(0.3); self.touch.tap(*pos); time.sleep(1.3); break
                    else:
                        time.sleep(0.5)
                    continue
                self.trees = tree_mask(img)
                self.ensure_nodes()
                if not self.stream:
                    time.sleep(0.5); continue
                rec = self.throw(streak, self.vis.timer(img), t_img)
                if rec is None:
                    continue
                throws += 1
                # 結果:連續數變了或跳出視窗
                end = time.time() + 2.5
                after = None
                while time.time() < end:
                    img2 = screencap()
                    s2 = self.vis.streak(img2)
                    if not self.vis.in_game(img2) or (s2 is not None and s2 != streak):
                        after = s2; break
                hit = after is not None and streak is not None and after > streak
                rec["hit"] = bool(hit)
                if hit:
                    self.caught[self.nodes[rec["pig"]]] = (time.time(), None)
                hits += hit
                log(f"{'套到' if hit else '沒套到'}  命中率 {hits}/{throws} = {hits / throws:.0%}")
                with open(REC, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except KeyboardInterrupt:
            log("手動停止")
        finally:
            if self.stream:
                self.stream.close()
            self.touch.close()
            log(f"結束:最高連續 {best},丟 {throws} 次,套到 {hits}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=50)
    ap.add_argument("--throws", type=int, default=0)
    Hunter(ap.parse_args()).run()

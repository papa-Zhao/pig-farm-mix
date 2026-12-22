"""MuMu 裝置:root shell 觸控(sendevent 到 Xiaomi Touchscreen)、截圖、豬 Node 搜尋、記憶體串流。全部只讀遊戲記憶體。"""
import subprocess, threading, time, struct
import numpy as np, cv2
from mumu_mem import ADB, DEV, sh, pid, maps, read

TOUCH = "/dev/input/event4"     # "Xiaomi Touchscreen",座標直接是 0..900 / 0..1600
SEG = 1.4                       # 豬每段 MoveTo 的時間(記憶體實測)


class Touch:
    def __init__(self):
        self.shell = subprocess.Popen([ADB, "-s", DEV, "shell"], stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.tid = 100

    def send(self, cmd):
        self.shell.stdin.write((cmd + "\n").encode()); self.shell.stdin.flush()

    @staticmethod
    def _ev(t, c, v):
        return f"sendevent {TOUCH} {t} {c} {v}"

    def down_cmd(self, x, y):
        self.tid += 1
        e = self._ev
        return " ; ".join([e(3, 47, 0), e(3, 57, self.tid), e(3, 53, int(x)), e(3, 54, int(y)), e(0, 0, 0)])

    def move_cmd(self, x, y):
        e = self._ev
        return " ; ".join([e(3, 47, 0), e(3, 53, int(x)), e(3, 54, int(y)), e(0, 0, 0)])

    def up_cmd(self, x=None, y=None):
        e = self._ev
        pos = [e(3, 53, int(x)), e(3, 54, int(y))] if x is not None else []
        return " ; ".join([e(3, 47, 0)] + pos + [e(0, 0, 0), e(3, 57, 4294967295), e(0, 0, 0)])

    def down(self, x, y): self.send(self.down_cmd(x, y))
    def move(self, x, y): self.send(self.move_cmd(x, y))
    def up(self, x=None, y=None): self.send(self.up_cmd(x, y))

    def tap(self, x, y):
        self.send(f"input tap {int(x)} {int(y)}")

    def close(self):
        # 注意:不要送「放開」,遊戲會把它當成一次丟繩
        try:
            self.shell.stdin.close(); self.shell.terminate()
        except Exception:
            pass


def screencap():
    r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap -p"], capture_output=True, timeout=10)
    return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)


def ptr_ok(a):
    # BLUE 的 heap 在 0x7b…,賺錢號在 0x7c8c…(每次開機/每台不同)→ 放寬到整個 0x70…~0x7f…
    return 0x700000000000 < a < 0x800000000000


def heap_regions(p):
    return [(s, e) for s, e, perm, name in maps(p) if perm.startswith("rw") and "scudo:primary" in name]


def find_pig_nodes(p, regs=None):
    """找所有 Sequence(MoveTo 1.4s, CallFunc) 的 target Node。回傳 Node 位址集合。"""
    regs = regs or heap_regions(p)
    nodes = set()
    for s, e in regs:
        d = read(p, s, e - s)
        n = len(d) // 8 * 8
        if n < 64:
            continue
        u = np.frombuffer(d[:n], np.uint32)
        f = u.view(np.float32)
        q = np.frombuffer(d[:n], np.uint64)
        idx = np.nonzero(u == np.float32(SEG).view(np.uint32))[0]
        for i in idx:
            if (i + 3) % 2 or i + 8 >= len(u):
                continue
            el = f[i + 1]
            if not (0 <= el <= SEG + 0.2):
                continue
            a0 = int(q[(i + 3) // 2]); a1 = int(q[(i + 5) // 2])
            if not (ptr_ok(a0) and ptr_ok(a1) and abs(f[i + 7] - 1.0) < 1e-4):
                continue
            mv = read(p, a0, 0x50)
            if len(mv) < 0x50 or abs(struct.unpack_from("<f", mv, 0x4c)[0] - SEG) > 1e-4:
                continue
            node = struct.unpack_from("<Q", mv, 0x30)[0]
            if ptr_ok(node):
                nodes.add(node)
    return nodes


class PigFinder:
    """用豬 Node 的 vptr 找場上所有豬。先在曾經有豬的 heap 區塊找(很快),找不到才全掃。"""

    def __init__(self, p):
        self.p = p
        self.regs = heap_regions(p)
        self.hot = set()      # 曾經出現豬的區塊 (s, e)
        from mumu_mem import IS_BLUE
        self.state_file = "mumu_state.json" if IS_BLUE else "mumu_state_money.json"
        try:
            import json
            st = json.load(open(self.state_file))
            self.vptrs = set(st["vptrs"]) if st.get("pid") == p else set()
        except Exception:
            self.vptrs = set()

    def _save(self):
        import json
        json.dump({"pid": self.p, "vptrs": sorted(self.vptrs)}, open(self.state_file, "w"))

    def learn(self):
        """從正在走的豬(MoveTo)學 vptr。"""
        before = set(self.vptrs)
        for n in find_pig_nodes(self.p, self.regs):
            self.vptrs.add(struct.unpack("<Q", read(self.p, n, 8))[0])
        if self.vptrs != before:
            self._save()

    def moving(self, nodes, wait=0.3):
        a = [node_pos(self.p, n) for n in nodes]
        time.sleep(wait)
        b = [node_pos(self.p, n) for n in nodes]
        return [n for n, x, y in zip(nodes, a, b) if x != y]

    def _scan(self, regs):
        out = set()
        for s, e in regs:
            d = read(self.p, s, e - s)
            n = len(d) // 8 * 8
            if n == 0:
                continue
            q = np.frombuffer(d[:n], np.uint64)
            for v in self.vptrs:
                for i in np.nonzero(q == v)[0]:
                    a = s + 8 * int(i)
                    if valid_pos(node_pos(self.p, a)):
                        out.add(a); self.hot.add((s, e))
        return out

    def find(self, full=False):
        if not self.vptrs:
            self.learn()
            if not self.vptrs:
                return []
            full = True
        nodes = self._scan(self.regs if full or not self.hot else sorted(self.hot))
        if not nodes and not full:
            nodes = self._scan(self.regs)
        return sorted(nodes)


def node_pos(p, node):
    d = read(p, node + 0x50, 8)
    return struct.unpack("<2f", d) if len(d) == 8 else None


def valid_pos(xy):
    return xy is not None and 0 <= xy[0] <= 330 and 100 <= xy[1] <= 360


class Stream:
    """在模擬器裡跑迴圈,連續讀每個 Node 的 _position(+0x50),約 50Hz。
    每筆帶模擬器時間戳;換算成本機時間 = 裝置時間 + offset(offset 取 本機收到時間-裝置時間 的最小值)。"""

    def __init__(self, p, nodes):
        self.p, self.nodes = p, list(nodes)
        self.lock = threading.Lock()
        self.rows = []          # (本機時間, np.array[(x,y)...])
        self.offset = None
        self.running = True
        reads = " ".join(f"dd if=/proc/{p}/mem bs=8 skip={(n + 0x50) // 8} count=1 2>/dev/null;" for n in self.nodes)
        script = f"while true; do echo -n T; date +%s%N; {reads} done"
        self.proc = subprocess.Popen([ADB, "-s", DEV, "exec-out", script], stdout=subprocess.PIPE, bufsize=0)
        self.th = threading.Thread(target=self._loop, daemon=True); self.th.start()

    def _loop(self):
        rec = 1 + 20 + 8 * len(self.nodes)
        buf = b""
        while self.running:
            chunk = self.proc.stdout.read(65536)
            if not chunk:
                break
            now = time.time()
            buf += chunk
            while len(buf) >= rec:
                if buf[0:1] != b"T" or buf[20:21] != b"\n":
                    i = buf.find(b"T", 1)
                    buf = buf[i:] if i > 0 else b""
                    continue
                try:
                    td = int(buf[1:20]) / 1e9
                except ValueError:
                    buf = buf[1:]; continue
                pos = np.frombuffer(buf[21:rec], np.float32).reshape(-1, 2).astype(float)
                buf = buf[rec:]
                off = now - td
                with self.lock:
                    self.offset = off if self.offset is None else min(self.offset, off)
                    self.rows.append((td, pos))
                    if len(self.rows) > 3000:
                        del self.rows[:1000]

    def history(self, secs=3.0):
        """回傳 (T 本機時間 array, P array[樣本, 豬, 2])。"""
        with self.lock:
            if not self.rows or self.offset is None:
                return None, None
            rows = list(self.rows)
            off = self.offset
        T = np.array([r[0] for r in rows]) + off
        k = np.searchsorted(T, T[-1] - secs)
        T = T[k:]
        P = np.stack([r[1] for r in rows[k:]])
        # 太密就抽樣到約 60Hz(相位估計的計算量)
        if len(T) > secs * 70:
            step = int(len(T) / (secs * 60))
            T, P = T[::step], P[::step]
        return T, P

    def close(self):
        self.running = False
        try:
            self.proc.kill()
        except Exception:
            pass
        sh("pkill -f 'echo -n T' 2>/dev/null; true")

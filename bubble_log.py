"""餵食後自動截下豬頭上的泡泡,配上體重增加量,用來對照 fukidashi1-5 是哪張圖(2026-12-16)。
routine.feed() 拖完飼料後開始連續截圖,偵測到有豬吃了就存到 logs\\feed_bubbles\\<時間>_L<級>_+<增重>_no<N>_<飼料>\\。
級距:第1級 ≥3.5、第2級 ≥2.5、第3級 ≥1.5、第4級 ≥0.5、第5級 0(算法見 memory mumu-feed-weight-odds)。
每一級都有 PER_LEVEL 份樣本後就不再截。任何錯誤都吞掉,不影響餵食。
2026-12-23:五級都收齊、對照圖做好後清掉截圖,只留空資料夾和 泡泡對照.png;資料夾不要刪,刪了會重新開始截圖。"""
import collections, glob, os, threading, time

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "logs", "feed_bubbles")
PER_LEVEL = 2


def level(delta):
    for lv, lo in ((1, 3.5), (2, 2.5), (3, 1.5), (4, 0.5)):
        if delta >= lo - 0.05:
            return lv
    return 5


def done():
    return all(len(glob.glob(os.path.join(OUT, f"*_L{lv}_*"))) >= PER_LEVEL for lv in range(1, 6))


class Watch:
    def __init__(self, screen):
        self.frames = collections.deque(maxlen=30)
        self.stopped = threading.Event()
        self.thread = None
        try:
            if not done():
                self.thread = threading.Thread(target=self._run, args=(screen,), daemon=True)
                self.thread.start()
        except Exception:                      # noqa: BLE001
            self.thread = None

    def _run(self, screen):
        t0 = time.time()
        while not self.stopped.is_set() and time.time() - t0 < 60:
            try:
                img = screen()
                if img is not None:
                    self.frames.append((time.time(), img))
            except Exception:                  # noqa: BLE001
                pass
            self.stopped.wait(0.3)

    def stop(self):
        self.stopped.set()
        if self.thread:
            self.thread.join(timeout=25)

    def save(self, no, food, before, after):
        """before / after = 吃之前、之後的 pig_data 體重(字串或數字)。回傳存檔資料夾或 None。"""
        try:
            if not self.thread:
                return None
            seen = time.time()
            time.sleep(1.5)                    # 泡泡約停留 3 秒,偵測到後再多收一點
            self.stop()
            delta = float(after) - float(before)
            d = os.path.join(OUT, f"{time.strftime('%m%d_%H%M%S')}_L{level(delta)}_+{delta:.1f}_no{no}_{food}")
            os.makedirs(d, exist_ok=True)
            for t, img in list(self.frames):
                if t >= seen - 8:
                    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    if ok:
                        buf.tofile(os.path.join(d, f"{t - seen:+05.1f}.jpg"))
            return d
        except Exception:                      # noqa: BLE001
            return None

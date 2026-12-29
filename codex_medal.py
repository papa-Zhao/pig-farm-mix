# -*- coding: utf-8 -*-
"""圖鑑的重量獎章(2026-12-26,使用者要求圖鑑網站顯示大小獎章):逐隻開遊戲圖鑑的詳細視窗,讀小章和大章。唯讀。

  python codex_medal.py blue|money [--all] [--max-sec 100]
      預設只讀:還沒讀過的、上次讀完之後又出貨過的、超過 7 天沒讀的;兩個章都有了就不再讀(獎章不會消失)。
      --all 全部重讀。到 --max-sec 就先收工並存檔,再跑一次會接著讀。自己拿/還 lock,不要先建。
      活動豬先讀;還沒有遊戲裁圖的(event_new.missing)順便裁圖、讀視窗上的養法,圖鑑網站要用(2026-12-29,以前 event_new.py 另外再開一次遊戲)。
  python codex_medal.py seed blue|money <資料夾>     從存好的詳細視窗截圖(檔名 卷-頁-格.png)讀,不開遊戲

輸出 codex_medal_<acct>.json:{"pigs": {pNo: {"s":小章, "l":大章, "max":最高體重, "at":讀的時間}}};codex_web_sync.py 拿去寫圖鑑網站的 md。
判讀:
  小章 = 詳細視窗左上角的紅色 S 獎章(templates\\medal_s.png)。「最高體重 ≤ 小章上限」的豬都有,2026-12-26 兩帳號 231 隻全部相符。
  大章 = 視窗上框出現藍色的章,或最高體重 ≥ 大章下限(網站 XT 表)。第一次出現時存 captures\\medal_new_*.png 並印「需要AI」。
    藍色 L 是照使用者手機版的列表頁(每格右上角:藍 L 大章、紅 S 小章、金豬鼻系統圖,亮 = 有、淡 = 沒有);
    兩個 AI 帳號都還沒有大章,詳細視窗上的樣子還沒看過。
  右上角的金色獎章(豬鼻子)是「系統圖全部完成」,不是重量獎章。模擬器的 18.2 版只有點開的視窗上有獎章,列表頁沒有標記。
  視窗上框(含右上角)出現紅 S、金色、藍色以外的章 → 也印「需要AI」。
  活動豬(Event 圖鑑)用詳細視窗的豬名(文字辨識)對是哪一隻;參考站沒有活動豬的門檻,所以大章只能靠「不認得的獎章」提醒。
結束代碼:0 = 讀完;1 = lock 存在;2 = 不在豬豬小屋;3 = 有格子讀不到;4 = 時間到還有剩。
"""
import atexit, datetime, difflib, glob, json, os, re, sys, time
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "templates")
STALE_DAYS = 7
LOCK_TEXT = "圖鑑獎章(自動)"
BAND, S_BOX, GOLD_BOX = (345, 375, 95, 745), (345, 430, 172, 268), (345, 430, 632, 730)      # y0,y1,x0,x1:視窗上框(章會蓋到的地方)、S 獎章、金色獎章
WEIGHT = (1130, 1180, 562, 772)


def J(name, default):
    try:
        return json.load(open(os.path.join(HERE, name), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def imread(path):
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def cut(img, b):
    return img[b[0]:b[1], b[2]:b[3]].astype(int)


def thresholds():
    """網站的體重門檻 {pNo: (小章上限, 大章下限)};0 = 參考站沒有資料。"""
    t = open(os.path.join(HERE, "圖鑑網站", "index.html"), encoding="utf-8").read()
    return {int(k): (v[1:3] + [0, 0])[:2] for k, v in json.loads(re.search(r"const XT=(\{.*?\});", t)[1]).items()}


def glyphs(img):
    """最高體重那格的字 → [(數字圖 或 None=小數點)],由左到右。"""
    g = 255 - cv2.cvtColor(img[WEIGHT[0]:WEIGHT[1], WEIGHT[2]:WEIGHT[3]], cv2.COLOR_BGR2GRAY)
    n, _, st, _ = cv2.connectedComponentsWithStats((g > 110).astype(np.uint8))
    out = []
    for x, y, w, h, a in st[1:]:
        if h >= 18 and w < 30:
            out.append((x, cv2.resize(g[y:y + h, x:x + w], (16, 24)).astype(int)))
        elif h < 8 and w < 8 and a >= 6 and y > 20:
            out.append((x, None))
    return [o[1] for o in sorted(out, key=lambda o: o[0])]


def read_weight(img, digits):
    s = ""
    for g in glyphs(img):
        if g is None:
            s += "."
        else:
            d = [np.abs(t - g).mean() for t in digits]
            if min(d) > 30:
                return None
            s += str(int(np.argmin(d)))
        if re.fullmatch(r"\d+\.\d", s):
            return float(s)
    return None


class Reader:
    def __init__(self):
        self.s, self.blank = imread(os.path.join(TPL, "medal_s.png")).astype(int), imread(os.path.join(TPL, "medal_blank.png")).astype(int)
        self.gold = imread(os.path.join(TPL, "medal_gold.png")).astype(int)
        d = cv2.imdecode(np.fromfile(os.path.join(TPL, "medal_digits.png"), np.uint8), cv2.IMREAD_GRAYSCALE)
        self.digits = [d[:, i * 16:i * 16 + 16].astype(int) for i in range(10)]
        self.limit = thresholds()

    def read(self, img, no):
        """→ (紀錄, 有沒有看到不認得的章)"""
        small = np.abs(cut(img, S_BOX) - self.s).mean() < 8
        diff = np.abs(cut(img, BAND) - self.blank).max(axis=2) > 60
        for box, known in ((S_BOX, small), (GOLD_BOX, np.abs(cut(img, GOLD_BOX) - self.gold).mean() < 8)):
            if known:
                diff[:, box[2] - BAND[2]:box[3] - BAND[2]] = False
        band = cut(img, BAND)
        blue = (diff & (band[..., 0] - band[..., 2] > 40)).sum() > 100
        w, big = read_weight(img, self.digits), self.limit.get(no, (0, 0))[1]
        return {"s": int(small), "l": int(bool(blue or (w and big and w >= big))), "max": w}, bool(diff.sum() > 150 and not blue)


def save(acct, pigs):
    json.dump({"pigs": {str(k): pigs[k] for k in sorted(pigs, key=int)}},
              open(os.path.join(HERE, f"codex_medal_{acct}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def note(acct, no, name, rec, odd, img, had_big):
    """大章或不認得的章第一次出現 → 存圖請 AI 看。"""
    if (rec["l"] and not had_big) or odd:
        path = os.path.join(HERE, "captures", f"medal_new_{acct}_{no}.png")
        cv2.imencode(".png", img)[1].tofile(path)
        print(f"需要AI:#{no} {name} {'第一個大章(最高體重 %skg)' % rec['max'] if rec['l'] else '有不認得的獎章'} → 看 {path},確認大章是不是藍色的 L")


def pending(acct, pigs, everything):
    """要讀的豬:一般圖鑑 [(卷, 頁, 格, pNo, 名稱)]、活動豬 {pNo}(還沒有遊戲裁圖的也算)。"""
    norm = lambda s: re.sub(r"[\s/()()]", "", s or "")
    last = {}
    for ln in open(os.path.join(HERE, "events.jsonl"), encoding="utf-8"):
        e = json.loads(ln) if ln.strip() else {}
        if e.get("account") == acct and e.get("kind") in ("ship", "gone"):
            last[norm(e.get("name"))] = e["t"].replace("T", " ")
    old = (datetime.datetime.now() - datetime.timedelta(days=STALE_DAYS)).strftime("%Y-%m-%d %H:%M")

    def due(no, name):
        r = pigs.get(str(no))
        return everything or not r or (not (r["s"] and r["l"]) and (r["at"] < old or last.get(norm(name), "")[:16] >= r["at"]))

    import event_new
    out = [(*map(int, x["list"].split("-")), x["pNo"], x["name"]) for x in J(f"codex_{acct}.json", {}).get("collected", [])
           if x["pNo"] is not None and due(x["pNo"], x["name"])]
    known = event_new.known()
    lost = event_new.missing(acct)
    return sorted(out), {n for n in event_new.in_codex(acct) if n in lost or due(n, known.get(n, {}).get("name"))}


def seed(acct, folder):
    rd, pigs = Reader(), J(f"codex_medal_{acct}.json", {}).get("pigs", {})
    info = {x["list"]: x for x in J(f"codex_{acct}.json", {}).get("collected", [])}
    for f in glob.glob(os.path.join(folder, "*-*-*.png")):
        x, img = info[os.path.basename(f)[:-4]], imread(f)
        rec, odd = rd.read(img, x["pNo"])
        note(acct, x["pNo"], x["name"], rec, odd, img, any(p["l"] for p in pigs.values()))
        pigs[str(x["pNo"])] = {**rec, "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(f)))}
    save(acct, pigs)
    return pigs


def summary(acct, pigs):
    print(f"{acct}:讀過 {len(pigs)} 種,小章 {sum(p['s'] for p in pigs.values())}、大章 {sum(p['l'] for p in pigs.values())}")


def read_events(C, S, want, shipped, read_open, record, bad):
    """Event 圖鑑裡找 want 的豬讀獎章;還沒有遊戲裁圖的順便裁。shipped = 這個帳號出貨過的全部活動豬,照出貨順序。
    圖鑑也照這個順序排,中間夾著系統圖的灰色剪影 → 第 i 隻不會排在第 i 格前面,前面的格子不用開。"""
    import event_new as E
    known, unsure = {n: b for n, b in E.known().items() if n in shipped}, []
    left, crop, seen = set(want), {n for n in want if not os.path.exists(os.path.join(E.IMG, f"{n}.png"))}, {}

    def ratio(d, n):
        return difflib.SequenceMatcher(None, d["name"] or "", known[n]["name"]).ratio()

    def who(img):
        """豬名夠像就是牠;字認錯太多(紅茶豬 → 訌尒豬)的先記下來,最後再用刪去法。"""
        d = E.parse_detail(img, E.ocr(img, f"medal_event_{C.DEVICE[-5:]}.png"))      # 兩台同時讀,檔名要分開
        no = max(known, key=lambda n: ratio(d, n), default=None)
        no = no if no is not None and ratio(d, no) >= .6 else None
        seen.update(no=no, d=d, img=img)
        b = known.pop(no, None)
        return (no, b["name"]) if no in left else None

    def next_page(tries):
        return S.turn_page(C.screen, lambda: S.tap(S.NEXT_PAGE, .8), tries=tries)

    def got(no, d, img, pic):
        left.discard(no)
        if no in crop and not E.keep(no, d, pic, img):
            bad.append(f"#{no} 的圖沒裁好")

    if C.goto_tab("codex") is None:
        bad.append("活動圖鑑開不起來")
        return
    S.swipe(800, S.TAB_Y, 200, S.TAB_Y)
    S.tap(E.EVENT_TAB, 2)
    cell, first = 0, lambda: min(shipped.index(n) for n in left)
    while cell + 6 <= first() and next_page(3):
        cell += 6
    while left:
        img = C.screen()
        head = img[320, 450].astype(int)                       # Event 的紅色標題列(BGR),一般卷是米白
        if head[2] - head[0] < 60:
            bad.append("沒有切到活動圖鑑")
            return
        for k in range(6):
            if not left or cell + k < first() or not S.looks_collected(S.crop_slot(img, k + 1)):
                continue
            shot = read_open(E.cell_xy(k), None, "(活動豬)", who)
            if shot is None:
                return
            pic = S.crop_slot(shot, k + 1)                     # 點過之後 NEW 標籤才會不見
            if seen["no"] is None:
                unsure.append((seen["d"], seen["img"], pic))
            elif seen["no"] in left:
                got(seen["no"], seen["d"], seen["img"], pic)
        if left and not next_page(1):
            break
        cell += 6
    for n in [n for n in shipped if n in left and n in known]:      # 名字認錯太多的:星數、時數一樣的格子裡名字最像的
        if same := [i for i, x in enumerate(unsure) if E.like(x[0], known[n])]:
            d, img, pic = unsure.pop(max(same, key=lambda i: ratio(unsure[i][0], n)))
            record(img, n, known[n]["name"])
            got(n, d, img, pic)
    blind = [n for n in shipped if n in left and n not in known]
    if len(blind) == len(unsure):                              # 完全沒有資料的豬:照出貨順序對到剩下的格子
        for n, (d, img, pic) in zip(blind, unsure):
            record(img, n, d["name"] or f"活動豬 {n}")
            got(n, d, img, pic)
    bad.extend(f"#{no} 在活動圖鑑對不到" for no in sorted(left))


def scan(acct, everything, max_sec):
    pigs = J(f"codex_medal_{acct}.json", {}).get("pigs", {})
    todo, events = pending(acct, pigs, everything)
    if not todo and not events:
        summary(acct, pigs)
        return 0
    os.environ["MUMU_DEV"] = "127.0.0.1:16416" if acct == "money" else "127.0.0.1:16384"      # clean.py import 前要設
    import clean as C
    import codex_sync as S
    import gamelock
    if (who := gamelock.take(C.LOCK, LOCK_TEXT, wait=600)) is not None:
        print(f"{who} 在用遊戲,這次不讀")
        return 1
    atexit.register(gamelock.drop, C.LOCK, LOCK_TEXT)
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB, C.TPL_NO, C.TPL_PANEL = (C.imread(os.path.join(C.TPL, f)) for f in ("tab_pen.png", "btn_no.png", "panel_time.png"))
    img = C.screen()
    if img is None or not C.pen_tab(img):
        print("畫面不在豬豬小屋,略過(不點任何東西)")
        return 2
    is_open = lambda im: im is not None and abs(im[1225, 450].astype(int) - (195, 255, 255)).max() < 25      # 視窗底色

    def wait(want, sec=4):
        end = time.time() + sec
        while time.time() < end:
            im = C.screen()
            if im is not None and is_open(im) == want:
                return im
        return None

    rd, cur, bad, t0, n = Reader(), None, [], time.time(), 0
    total = len(todo) + len(events)

    def record(img, no, name):
        nonlocal n
        rec, odd = rd.read(img, no)
        note(acct, no, name, rec, odd, img, any(x["l"] for x in pigs.values()))
        before = pigs.get(str(no), {})
        rec["s"], rec["l"] = rec["s"] | before.get("s", 0), rec["l"] | before.get("l", 0)
        if rec["max"] is None:
            bad.append(f"#{no} {name} 讀不到最高體重")
        pigs[str(no)] = {**rec, "at": time.strftime("%Y-%m-%d %H:%M")}
        n += 1

    def read_open(xy, no, name, who=None):
        """點開一格 → 讀獎章 → 關掉。回傳關掉後的畫面;視窗沒正常開關 → None(要重新翻頁)。
        who(截圖) → (pNo, 名稱):活動豬打開才知道是哪一隻;None = 不用讀。"""
        S.tap(xy, .25)
        if wait(True) is None:
            bad.append(f"#{no} {name} 點不開")
            return None
        time.sleep(.15)                                        # 視窗彈出動畫停了再讀
        img = C.screen()
        if who:
            no, name = who(img) or (None, None)
        if no is not None:
            record(img, no, name)
        S.tap(S.CLOSE_X, .25)
        return wait(False)

    try:
        if events:
            import event_new
            read_events(C, S, events, event_new.in_codex(acct), read_open, record, bad)
            if todo:                                           # 活動頁的卷標列不一樣:從小屋再進圖鑑才會回到第 1 卷
                C.goto_tab("pen")
        for v, p, s, no, name in todo:
            if time.time() - t0 > max_sec:
                break
            if cur != (v, p):
                if cur and cur[0] == v and p > cur[1]:
                    ok = all(S.turn_page(C.screen, lambda: S.tap(S.NEXT_PAGE, .6)) for _ in range(p - cur[1]))
                else:
                    ok = S.goto_page(v, p)
                if not ok:
                    bad.append(f"第{v}卷第{p}頁翻不到")
                    cur = None
                    continue
                cur = (v, p)
            if read_open((S.SLOT_XS[(s - 1) % 2] + 170, S.SLOT_YS[(s - 1) // 2] + 110), no, name) is None:
                cur = None
    finally:
        save(acct, pigs)
        if C.goto_tab("pen") is None:
            print("需要AI:讀完獎章回不到豬豬小屋(有視窗關不掉)")
    summary(acct, pigs)
    print(f"這次讀 {n} 種,{time.time() - t0:.0f} 秒")
    for b in bad:
        print("讀不到(下次再試):" + b)
    left = total - n - len(bad)
    if left > 0:
        print(f"時間到,還有約 {left} 種沒讀 → 再跑一次")
        return 4
    return 3 if bad else 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if a and a[0] == "seed":
        summary(a[1], seed(a[1], a[2]))
        return 0
    if not a or a[0] not in ("blue", "money"):
        sys.exit(__doc__)
    return scan(a[0], "--all" in a, float(a[a.index("--max-sec") + 1]) if "--max-sec" in a else 100)


if __name__ == "__main__":
    sys.exit(main())

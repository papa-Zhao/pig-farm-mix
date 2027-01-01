r"""小屋上方的活動看板(出貨活動):每天看一次、到了領獎期間自動領(2026-12-22,使用者要求「獎勵領取」)。
任務頁的獎勵由 weekly_missions.py 每天領,這支只管看板,兩邊不重複。

    python event_board.py [money]            # 看一次:報名了沒、出貨幾頭、活動和領獎期間;在領獎期間就領
    python event_board.py [money] --due      # 只問「現在要不要看」(不碰遊戲):印 DUE=1 / DUE=0
    python event_board.py [money] --in-lock  # hourly.py 在自己的 lock 底下呼叫
    python event_board.py --hunt "2027-01-01 12:00" "2027-01-03 12:00" 2026   # 手動記一場期間限定狩獵(看板圖上有、程式沒讀到時)
看板下面的預告也讀(2026-12-29):「期間限定狩獵」= 只開兩天、用活動券、抓得到去年全部月限定豬的場地 → 活動券先留著(hunt_daily.event_option)。
看板換了內容 → 記 news、整頁存成 captures\event_<帳號>_board.png,日報的 AI 看一次(daily_prep.py 會印)。
看板獎勵不是達標就自動給:活動結束後約 3 天內要點看板領,逾期作廢(2026-12 聖誕活動:12/24 12:00 ~ 12/27 23:59)。
輸出給 hourly 用的行:「自動:…」寫進紀錄、「需要AI:…」叫醒 AI。
還沒看過的畫面(領獎、報名)只做這幾件事:按 OK、按寫著「領取」的鈕;畫面有 購買/儲值/pt/影片 就不按。每一步都存截圖。
狀態檔 event_board.json;截圖 captures\event_<帳號>_*.png(每次覆蓋)。
"""
import datetime as dt, difflib, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "event_board.json")
BOARD, BOARD_BOX = (545, 410), (400, 320, 700, 480)
PAGE_X = (844, 75)
FMT = "%Y-%m-%d %H:%M"
NOON = (12, 5)                    # 活動都在 12:00 換 → 每天 12:05 之後第一輪巡場看一次
BAD = ("購買", "儲值", "消費", "影片", "廣告")


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(acc, s):
    d = load()                    # 兩個帳號的巡場可能同時寫 → 寫之前重讀,只換自己那份
    d[acc] = s
    tmp = f"{STATE}.{acc}.tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def when(s):
    try:
        return dt.datetime.strptime(s or "", FMT)
    except ValueError:
        return None


def hunts(text, now):
    """看板預告的期間限定狩獵 → [{from, to, year}];year = 抓得到哪一年的月限定豬。
    預告的年份是藝術字,常讀壞(2027/1/1 → 202刃1/1)→ 只認月日時間,年份取離現在最近的。"""
    day = r"(1[0-2]|[1-9])/(\d{1,2})[(（《](\d{1,2})[:：](\d{2})"
    out = []
    for m in re.finditer(r"活動期間.{0,20}?" + day + r"[)）]?~" + day, re.sub(r"[〜～~\-－—一]+", "~", text)):
        about = m.string[max(0, m.start() - 60):m.end() + 150]
        if not re.search("限定狩獵|限定豬", about):
            continue
        g = [int(x) for x in m.groups()]
        try:
            a = min((dt.datetime(now.year + k, *g[:4]) for k in (-1, 0, 1)), key=lambda x: abs(x - now))
            b = dt.datetime(a.year, *g[4:])
        except ValueError:
            continue
        b = b.replace(year=b.year + 1) if b < a else b
        y = re.search(r"(20\d\d)年.{0,3}(?:月限定|狩獵)", about)
        if b > now and b - a < dt.timedelta(days=15):
            out.append(dict([("from", a.strftime(FMT)), ("to", b.strftime(FMT)), ("year", int(y[1]) if y else a.year - 1)]))
    return out


def limited(now=None):
    """還沒結束、最近的一場期間限定狩獵 (開始, 結束, 哪一年的豬);沒有 → None。兩個帳號哪個讀到都算。"""
    got = [(when(h.get("from")), when(h.get("to")), h.get("year")) for s in load().values() for h in s.get("hunts") or []]
    return min((x for x in got if x[0] and x[1] and x[1] > (now or dt.datetime.now())), default=None)


def running(now=None):
    """期間限定狩獵場正開著 → 關掉的時間;沒開 → None。開著時小屋的空位都留給活動豬:不配種、生好的小豬先不接(使用者 2027-01-01)。"""
    now = now or dt.datetime.now()
    lim = limited(now)
    return lim[1] if lim and lim[0] <= now else None


def note_hunts(s, new, now):
    """記進這個帳號的狀態;過期的丟掉,時間重疊的當成同一場(先記的為準,才不會蓋掉手動改的)。回傳這次才知道的。"""
    old = [h for h in s.get("hunts") or [] if (when(h.get("to")) or now) > now]
    fresh = [h for h in new if not any(h["from"] < o["to"] and o["from"] < h["to"] for o in old)]
    s["hunts"] = old + fresh
    return fresh


def news(now=None):
    """看板 24 小時內換過內容 → 給日報 AI 的一行。程式只認得字,一年一次的活動讀漏了就沒了 → 換內容時圖也看一次。"""
    now = now or dt.datetime.now()
    for acc, s in load().items():
        if (t := when(s.get("news"))) and now - t < dt.timedelta(hours=24):
            had = "、".join(f"{h['from']} ~ {h['to']}" for h in s.get("hunts") or []) or "沒有"
            return [f"活動看板換了內容 → 看一次 captures\\event_{acc}_board.png 有沒有預告「期間限定狩獵」(程式讀到的:{had});"
                    "有、但程式沒讀到或時間不對 → python event_board.py --hunt \"2027-01-01 12:00\" \"2027-01-03 12:00\" 2026(開始、結束、哪一年的豬)"]
    return []


def claimable(s, now):
    a, b = when(s.get("claim_from")), when(s.get("claim_to"))
    return bool(a and b and a <= now <= b and not s.get("claimed") and s.get("signed"))


def due(s, now=None):
    now = now or dt.datetime.now()
    last = when(s.get("checked"))
    if last is None:
        return True
    if claimable(s, now):         # 領獎期間還沒領到:每 6 小時試一次
        return last < when(s["claim_from"]) or now - last >= dt.timedelta(hours=6)
    noon = now.replace(hour=NOON[0], minute=NOON[1], second=0, microsecond=0)
    if now < noon:
        noon -= dt.timedelta(days=1)
    return last < noon


def periods(text, now):
    """網頁文字(去空白)→ (活動開始, 結束, 領獎開始, 領獎結束),讀不到的是 None。"""
    t = re.sub(r"[〜～~\-－—一]+", "~", text)
    one = r"(?:(\d{4})[年/])?(\d{1,2})[月/](\d{1,2})日?[(（](\d{1,2})[:：](\d{2})[)）]"

    def get(label):
        for m in re.finditer(label + r"\D{0,6}" + one + r"\D{0,3}" + one, t):
            g = m.groups()
            y = int(g[0] or now.year)
            try:
                a = dt.datetime(y, *map(int, g[1:5]))
                b = dt.datetime(int(g[5] or y), *map(int, g[6:10]))
            except ValueError:
                continue
            if b < a:
                b = b.replace(year=b.year + 1)
            return a.strftime(FMT), b.strftime(FMT)
        return None, None
    return get("活動日期") + get("領取時間")


# ---------- 遊戲 ----------
def run(money):
    acc = "money" if money else "blue"
    if money:
        os.environ["MUMU_DEV"] = "127.0.0.1:16416"
    else:
        os.environ.pop("MUMU_DEV", None)
    os.chdir(HERE)
    argv, sys.argv = sys.argv, ["hunt_auto.py", acc, "草原", "普通"]      # 借 hunt_auto 的 OCR / 按鈕樣板(它開頭會讀參數)
    import hunt_auto as H
    sys.argv = argv
    C, now = H.C, dt.datetime.now()
    C.adb("connect", C.DEVICE)
    C.TPL_TAB, C.TPL_NO, C.TPL_PANEL = (C.imread(os.path.join(C.TPL, f)) for f in ("tab_pen.png", "btn_no.png", "panel_time.png"))
    old = load().get(acc, {})
    shot = lambda img, n: C.imwrite(os.path.join(HERE, "captures", f"event_{acc}_{n}.png"), img)

    def board():
        img = C.goto_tab("pen")
        if img is None:
            raise RuntimeError("回不到豬豬小屋")
        t = H.text_of(H.ocr(img, BOARD_BOX, 3))
        m = re.search(r"(\d+)\D*$", t)          # 「活動已報名 ×82」:藝術字常只讀到數字;有數字 = 報名了
        return t, int(m.group(1)) if m else None

    text, n = board()
    s = dict(old, checked=now.strftime(FMT), board=text[:40])
    s["signed"], s["n"] = "已報" in text or n is not None or bool(old.get("signed") and claimable(old, now)), n
    C.tap(*BOARD); time.sleep(3)
    img = H.screen()
    if C.pen_tab(img) and C.popup(img) is None:     # 點了還在小屋 → 現在沒有活動看板(點到天空,沒有作用)
        s.update(signed=None, n=None)
        save(acc, s)
        print(f"活動看板:現在沒有活動({text[:30] or '沒看板'})")
        return 0
    got, page = [], ""
    for i in range(6):                          # 領獎視窗:只按 OK / 領取
        img = H.screen()
        boxes = H.ocr(img)
        t = H.text_of(boxes)
        ok = H.btn(img, "btn_ok")
        hit = next((b for b in boxes if re.fullmatch(r"(全部)?領取(獎勵|獎品)?", b[4])), None) if claimable(s, now) else None
        if not ok and not hit:
            break
        shot(img, f"claim{i}")
        if any(w in t for w in BAD):
            s["odd"] = t[:120]
            break
        got.append(t[:150])
        C.tap(*(ok or (hit[0] + hit[2] // 2, hit[1] + hit[3] // 2))); time.sleep(2)
    prev, whole = None, []
    for i in range(9):                          # 往下捲、讀日期
        img = H.screen()
        t = H.text_of(H.ocr(img, (0, 130, 900, 1400), 1))
        if i == 0:
            shot(img, "page")
        if t == prev:
            break
        prev, page = t, page + "|" + t
        whole.append(C.cv2.resize(img[130:1400], None, fx=.5, fy=.5, interpolation=C.cv2.INTER_AREA))
        if "領取時間" in t and periods(page, now)[3]:
            break
        C.adb("shell", "input", "swipe", "450", "1300", "450", "600", "900"); time.sleep(1.3)
    img = H.screen()
    if C.popup(img) is not None:
        C.dismiss(img)
    else:
        C.tap(*PAGE_X); time.sleep(1.2)
    a, b, ca, cb = periods(page, now)
    for h in note_hunts(s, hunts(page, now), now):
        print(f"自動:看板預告 {h['from'][5:]} ~ {h['to'][5:]} 期間限定狩獵(抓得到 {h['year']} 年的月限定豬),活動券先留著")
    if difflib.SequenceMatcher(None, page[:600], old.get("page") or "").ratio() < 0.7:      # 換了內容(同一頁每天讀到的字差一點點)
        s["page"], s["news"] = page[:600], now.strftime(FMT)
        shot(C.np.hstack(whole[:4]), "board")
    if b and b != old.get("end"):               # 換了一個活動 → 重新計
        s.update(claimed=False, tries=0, asked=False)
    for k, v in (("start", a), ("end", b), ("claim_from", ca), ("claim_to", cb)):
        if v:
            s[k] = v
    text2, n2 = board()
    if claimable(s, now):
        if any(re.search("獲得|領取|獎勵|系統圖|狩獵券", x) for x in got):
            s["claimed"], s["got"] = True, got
            print("自動:領取活動獎勵(出貨活動看板)")
        else:
            s["tries"] = s.get("tries", 0) + 1
            print(f"活動獎勵還沒領到(第 {s['tries']} 次;截圖 captures\\event_{acc}_page.png)")
            if s["tries"] >= 2 and not s.get("asked"):
                s["asked"] = True
                print(f"需要AI:活動看板領不到獎勵,{s['claim_to']} 前要領(看 captures\\event_{acc}_page.png、python event_board.py)")
    elif not s["signed"] and b and now < when(b) and not s.get("asked"):
        s["asked"] = True
        print(f"需要AI:新活動還沒報名(到 {b};小屋看板 {BOARD} 點進去報名,免費)")
    save(acc, s)
    print(f"活動看板:{'已報名' if s['signed'] else '沒報名'},出貨 {n if n is not None else '?'} 頭;活動 {s.get('start')}~{s.get('end')};"
          f"領獎 {s.get('claim_from')}~{s.get('claim_to')}{'(已領)' if s.get('claimed') else ''}")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    money = "money" in sys.argv[1:]
    acc = "money" if money else "blue"
    if "--due" in sys.argv:
        print("DUE=%d" % due(load().get(acc, {})))
        return 0
    if "--hunt" in sys.argv:
        a, b, y = sys.argv[sys.argv.index("--hunt") + 1:][:3]
        if not (when(a) and when(b) and when(a) < when(b)):
            sys.exit("時間要寫成 2027-01-01 12:00")
        for who in ("blue", "money"):           # 兩個帳號都改:limited 是哪個讀到都算
            save(who, dict(load().get(who, {}), hunts=[{"from": a, "to": b, "year": int(y)}]))
        print("期間限定狩獵:", limited())
        return 0
    lock = os.path.join(HERE, "busy_money.lock" if money else "busy.lock")
    mine = "--in-lock" not in sys.argv
    if mine:
        if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 1800:
            print("遊戲被占用:", open(lock, encoding="utf-8").read())
            return 1
        open(lock, "w", encoding="utf-8").write("活動看板(自動)")
    try:
        return run(money)
    except Exception as e:                      # noqa: BLE001
        print(f"活動看板失敗:{str(e)[:120]}")
        return 2
    finally:
        if mine and os.path.exists(lock) and "活動看板" in open(lock, encoding="utf-8").read():
            os.remove(lock)


if __name__ == "__main__":
    sys.exit(main())

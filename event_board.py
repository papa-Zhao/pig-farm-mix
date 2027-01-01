r"""小屋上方的活動看板:每一場活動自己報名、每天看一次、到了領獎期間自己領(2026-12-22 領獎;2027-01-01 使用者要求「將之後每次活動加入自動化流程內」→ 報名也自動)。
任務頁的獎勵由 weekly_missions.py 每天領,這支只管看板,兩邊不重複。活動哪天開始、結束在 event_dates.py。

    python event_board.py [money]            # 看一次:還沒報名就報名、可以領就領
    python event_board.py [money] --due      # 只問「現在要不要看」(不碰遊戲):印 DUE=1 / DUE=0
    python event_board.py [money] --in-lock  # hourly.py 在自己的 lock 底下呼叫
    python event_board.py [money] --done     # 人或 AI 已經報名 / 領完這一場 → 記下來,不再試
    python event_board.py --hunt "2027-01-01 12:00" "2027-01-03 12:00" 2026   # 手動記一場期間限定狩獵(看板圖上有、程式沒讀到時);--hunt off = 記錯了,拿掉
什麼時候看(due):活動開始了還沒報名、領獎期間還沒領 → 每輪巡場都試;其他每天 12:05 後第一輪看一次。
  報名排在出貨前面(hourly.py):報名之後出的貨才算。獎勵不是達標就給,活動結束後約 3 天內要點看板領,逾期作廢。
看板下面的預告也讀(2026-12-29):「期間限定狩獵」= 只開兩天、用活動券、抓得到去年全部月限定豬的場地 → 活動券先留著(hunt_daily.event_option)。
看板換了內容 → 記 news、整頁存成 captures\event_<帳號>_board.png,日報的 AI 看一次(daily_prep.py 會印)。
輸出給 hourly 用的行:「自動:…」寫進紀錄、「需要AI:…」叫醒 AI(同一件事連續 TRIES 輪沒成才叫)。
按鈕的字和位置是從遊戲程式讀出來的(2027-01-01);只按 參加 / 領取獎品 / 領取 / 關閉 / OK,視窗寫著 購買/儲值/影片 或要填寄送資料就不按。
狀態檔 event_board.json(joined / claimed = 報名、領完的是哪一場,用開始時間記);每一步的截圖 captures\event_<帳號>_step*.png。
"""
import datetime as dt, difflib, json, os, re, sys, time

import event_dates
from event_dates import FMT, periods, when          # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "event_board.json")
BOARD = (545, 410)                # 點看板的位置;看板的字由 pen_label.board 讀
PAGE_X = (844, 75)
NOON = (12, 5)                    # 活動都在 12:00 換 → 每天 12:05 之後第一輪巡場看一次
BAD = ("購買", "儲值", "消費", "影片", "廣告", "寄送", "地址", "コース")      # 最後三個:要填寄送資料、選課程的,交給 AI / 使用者
POP = (40, 490, 860, 1180)        # 視窗出現的範圍(上面是看板本身,下面是分享圖示)
# 遊戲座標 × 2.8125 = 900x1600 的螢幕座標;這些鈕畫在視窗中心的固定距離(用舊截圖的「好/不好/OK」對過換算)
JOIN_XY = (450, 856)              # 「你想參加這個活動嗎?」視窗上面那顆「參加」(下面 y=1025 是「活動詳細」)
PRIZE_XY = (450, 987)             # 得到獎品的視窗「領取獎品」
CARD_XY = (450, 1100)             # 賓果卡、集章卡中間那顆「領取獎品」/「領取」(只有領獎期間有)
SHUT_XY = ((776, 1100), (613, 1100))      # 賓果卡、集章卡右邊的「關閉」:三顆鈕時、兩顆鈕時(按錯那個是空的)
CARD_ROW = (0, 1040, 900, 1165)           # 那排鈕
TRIES = 3                         # 同一件事連續幾輪沒成 → 叫醒 AI,之後每 RETRY_H 小時再試
RETRY_H = 6
OVER = dt.timedelta(days=7)       # 期間限定狩獵場結束這麼久以後,地圖上再看到才算新的一場
OPEN_WAIT = 4                     # 分鐘:巡場遇到活動快開始 → 等它開、報名完再出貨(賺錢號 11:58 那輪)
HAND = ("骰子", "寶箱")           # 出貨拿到的骰子、鑰匙要自己去看板用掉;那個畫面還沒看過 → 程式不點,叫醒 AI 用
HAND_LAST = 5                     # 小時:結束前這麼久叫醒 AI 用掉剩下的


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(acc, s):
    """只換自己帳號那份。兩個帳號可能同時寫(2027-01-01 實測:同一瞬間寫會蓋掉對方的)→ 一次一個。"""
    hold, tmp = STATE + ".lock", f"{STATE}.{acc}.tmp"
    for _ in range(60):
        try:
            os.close(os.open(hold, os.O_CREAT | os.O_EXCL))
            break
        except OSError:
            time.sleep(.05)       # 3 秒都拿不到 = 上次當掉留下的 → 照寫
    try:
        d = load()
        d[acc] = s
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        for k in range(20):
            try:
                os.replace(tmp, STATE)
                break
            except OSError:       # 另一個帳號剛好在讀
                if k == 19:
                    raise
                time.sleep(.05)
    finally:
        try:
            os.remove(hold)
        except OSError:
            pass


# ---------- 期間限定狩獵場 ----------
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


def all_hunts():
    """記過的期間限定狩獵 [(開始, 結束, 哪一年的豬)]。兩個帳號哪個讀到都算;看板沒讀到的,用遊戲檔案裡的圖名推(event_dates.hunts,2027-01-01)。"""
    got = [x for x in ((when(h.get("from")), when(h.get("to")), h.get("year")) for s in load().values() for h in s.get("hunts") or []) if x[0] and x[1]]
    return got + [g for g in event_dates.hunts() if not any(g[0] < b and a < g[1] for a, b, _ in got)]


def limited(now=None):
    """還沒結束、最近的一場期間限定狩獵 (開始, 結束, 哪一年的豬);沒有 → None。"""
    now = now or dt.datetime.now()
    return min((x for x in all_hunts() if x[1] > now), default=None)


def running(now=None):
    """期間限定狩獵場正開著 → 關掉的時間;沒開 → None。開著時小屋的空位都留給活動豬:不配種、生好的小豬先不接(使用者 2027-01-01)。"""
    now = now or dt.datetime.now()
    lim = limited(now)
    return lim[1] if lim and lim[0] <= now else None


def note_hunts(s, new, now):
    """記進這個帳號的狀態;結束超過 OVER 的丟掉,時間重疊的當成同一場(先記的為準,才不會蓋掉手動改的)。回傳這次才知道的。"""
    had = [h for h in s.get("hunts") or [] if (when(h.get("to")) or now) + OVER > now]
    keep, fresh = [], []
    for h, out in [(h, keep) for h in had] + [(h, fresh) for h in new]:
        if not any(h["from"] < o["to"] and o["from"] < h["to"] for o in keep + fresh):
            out.append(h)
    s["hunts"] = keep + fresh
    return fresh


def found_open(acc, now=None):
    """打開狩獵地圖時看到「期間限定」的場地、但沒有預告(hunt_auto.py 呼叫)→ 先記成從最近一次 12:00 起開兩天,抓去年的豬。回傳紀錄用的一句話。
    正開著的、OVER 內才結束的(地圖可能還沒換掉)不算。"""
    now = now or dt.datetime.now()
    if any(a <= now < b + OVER for a, b, _ in all_hunts()):
        return None
    a = now.replace(hour=12, minute=0, second=0, microsecond=0)
    a -= dt.timedelta(days=1 if a > now else 0)
    h = {"from": a.strftime(FMT), "to": (a + dt.timedelta(days=2)).strftime(FMT), "year": a.year - 1}
    s = load().get(acc, {})
    save(acc, dict(s, hunts=[h] + [x for x in s.get("hunts") or [] if not (x["from"] < h["to"] and h["from"] < x["to"])], news=now.strftime(FMT)))
    return f"地圖上有期間限定狩獵場,看板沒預告 → 先當成開到 {h['to'][5:]}"


def news(now=None):
    """看板 24 小時內換過內容 → 給日報 AI 的一行。程式只認得字,一年一次的活動讀漏了就沒了 → 換內容時圖也看一次。"""
    now = now or dt.datetime.now()
    for acc, s in load().items():
        if (t := when(s.get("news"))) and now - t < dt.timedelta(hours=24):
            had = "、".join(f"{h['from']} ~ {h['to']}" for h in s.get("hunts") or []) or "沒有"
            return [f"活動看板換了內容 → 看一次 captures\\event_{acc}_board.png 有沒有預告「期間限定狩獵」(程式讀到的:{had});"
                    "有、但程式沒讀到或時間不對 → python event_board.py --hunt \"2027-01-01 12:00\" \"2027-01-03 12:00\" 2026(開始、結束、哪一年的豬)"]
    return []


# ---------- 報名、領獎的時間 ----------
def stage(s, now):
    """現在是哪一場活動的什麼階段 → ("open" 可以報名、出貨有算 / "claim" 領獎期間, 那場活動);都不是 → (None, None)。
    時間用 event_dates 的;那邊沒有的活動才用看板頁讀到的(看圖認字,可能差一兩個數字)。"""
    known, mine = event_dates.events(), {k: when(s.get(k)) for k in ("start", "end", "claim_from", "claim_to")}
    if mine["start"] and any(e["start"] <= (mine["claim_to"] or mine["end"] or mine["start"]) and mine["start"] <= e["claim_to"] for e in known):
        mine = dict.fromkeys(mine)
    for e in known + [mine]:
        if e["start"] and e["end"] and e["start"] <= now < e["end"]:
            return "open", e
        if e["start"] and e.get("claim_from") and e.get("claim_to") and e["claim_from"] <= now <= e["claim_to"]:
            return "claim", e
    return None, None


def finished(s, kind, e):
    """這一場報名了沒(open)/ 領完了沒(claim)。"""
    return s.get("joined" if kind == "open" else "claimed") == e["start"].strftime(FMT)


def mark(kind, e):
    return f"{kind} {e['start']:{FMT}}"


def tries(s, kind, e):
    t = s.get("tries")
    return t.get(mark(kind, e), 0) if isinstance(t, dict) else 0


def due(s, now=None):
    """現在要不要點看板。"""
    now = now or dt.datetime.now()
    last = when(s.get("checked"))
    if last is None or last > now:
        return True
    kind, e = stage(s, now)
    if kind and not finished(s, kind, e):           # 還沒報名 / 還沒領 → 每輪都試
        first = last < (e["start"] if kind == "open" else e["claim_from"])
        return first or now - last >= (dt.timedelta(minutes=30) if tries(s, kind, e) < TRIES else dt.timedelta(hours=RETRY_H))
    if kind == "open" and e.get("kind") in HAND:    # 骰子、寶箱的看板程式沒看過 → 報名後就不點,領獎期間再點
        return False
    noon = now.replace(hour=NOON[0], minute=NOON[1], second=0, microsecond=0)
    if now < noon:
        noon -= dt.timedelta(days=1)
    return last < noon


def urgent(s, now=None):
    """活動開始了、還沒報名 → 這輪要在出貨之前先報名。"""
    now = now or dt.datetime.now()
    kind, e = stage(s, now)
    return kind == "open" and not finished(s, kind, e) and due(s, now)


def stuck(s, now=None):
    """這一場試了 TRIES-1 次還沒報上 / 沒領到 → 這個階段開始的時間(hourly.py 拿去重開遊戲,讓它重新讀活動資料);其他 → None。"""
    kind, e = stage(s, now or dt.datetime.now())
    return e["start" if kind == "open" else "claim_from"] if kind and not finished(s, kind, e) and tries(s, kind, e) == TRIES - 1 else None


def opening(now=None):
    """OPEN_WAIT 分鐘內有活動要開始 → 還要等幾秒(多等 20 秒讓看板換好);沒有 → 0。"""
    now = now or dt.datetime.now()
    left = [(e["start"] - now).total_seconds() for e in event_dates.events()]
    return min((x + 20 for x in left if 0 < x <= OPEN_WAIT * 60), default=0)


def closing(now=None):
    """現在開著的期間限定狩獵場、要報名的活動,最早結束的時間;都沒有 → None。sweeper.py 在結束前多巡一輪用。"""
    now = now or dt.datetime.now()
    return min([x for x in [running(now)] + [e["end"] for e in event_dates.events() if e["start"] <= now < e["end"]] if x], default=None)


def remind(acc, now=None):
    """骰子、寶箱活動:出貨拿到的骰子、鑰匙不用掉就作廢 → 開始滿一天、結束前 HAND_LAST 小時各叫醒 AI 一次。回傳要給 AI 的句子。"""
    now, s = now or dt.datetime.now(), load().get(acc, {})
    kind, e = stage(s, now)
    if kind != "open" or e.get("kind") not in HAND or not finished(s, kind, e):
        return []
    part = "最後" if e["end"] - now <= dt.timedelta(hours=HAND_LAST) else "第一次" if now - e["start"] >= dt.timedelta(days=1) else ""
    key, had = f"{part} {e['start']:{FMT}}", list(s.get("asked") or []) if isinstance(s.get("asked"), list) else []
    if not part or key in had:
        return []
    save(acc, dict(s, asked=had[-5:] + [key]))
    use = "骰子擲完" if e["kind"] == "骰子" else "鑰匙拿去開寶箱"
    return [f"{e['kind']}活動:把手上免費的{use}({'最後一次,' if part == '最後' else ''}{e['end']:%m-%d %H:%M} 結束後作廢;小屋看板 {BOARD} 點進去,要花 pt 的不買,照 rules_full.md「活動看板」做)"]


def short(acc, now=None):
    """日報用的一小段:活動報名了沒、領了沒、下一場哪天。沒事 → ""。"""
    now, s = now or dt.datetime.now(), load().get(acc, {})
    kind, e = stage(s, now)
    if kind == "open":
        import event_plan
        n = event_plan.short(acc, now)
        return f"{e.get('kind') or ''}活動{'已報名' if finished(s, kind, e) else '還沒報名(每輪都會再試)'}{f' {n}' if n else ''}(至 {e['end']:%m/%d %H:%M})"
    if kind == "claim":
        return f"{e.get('kind') or ''}活動獎勵{'已領' if finished(s, kind, e) else '還沒領到'}(至 {e['claim_to']:%m/%d %H:%M})"
    soon = next((e for e in event_dates.events() if dt.timedelta(0) < e["start"] - now <= dt.timedelta(days=4)), None)
    return f"{soon.get('kind') or '下一場'}活動 {soon['start']:%m/%d %H:%M} 開始(自動報名)" if soon else ""


# ---------- 視窗(這段不碰遊戲,selftest.py 用假畫面測) ----------
TAKE, SHUT = r"領取(?:.?品)?", "關閉"            # 鈕上的字(整顆鈕都是這個字才算;「獎」常被認成別的字)


def what(t):
    """看板跳出來的視窗是哪一種(字是遊戲程式裡的原文)。認不得 → ""。"""
    if any(w in t for w in BAD):
        return "bad"                            # 要花錢、要填資料 → 不按
    for k, words in (("join", "參加這個活動|想參加"), ("joined", "參加過"), ("none", "沒有獲得|沒有中獎|遺憾"), ("won", "獲得了|恭喜|中獎"), ("none", "感謝您")):
        if re.search(words, t):
            return k
    return ""


def handle(see, tap, claiming, wait=time.sleep):
    """點開看板之後,一個視窗一個視窗處理,到公告頁打開、回到小屋、或碰到不能按的為止。
    see() → (種類, 視窗文字, at);種類 = page 公告頁 / pen 乾淨的小屋 / card 賓果卡、集章卡 / what() 那幾種;at(字…) → 整顆鈕剛好寫這個字的位置,沒有 → None。
    不能按、認不得的視窗只按「關閉 / 不好」離開,不用固定位置(那裡可能剛好是「購買」)。回傳 end = 停在哪、join = 按了幾次參加、joined = 看到報名成功、got = 得到獎品的視窗文字、none = 看到「沒有獎品」、odd = 不能按或認不得的畫面。"""
    r, blank, k = dict(end="", join=0, joined=False, got=[], none=False, odd=""), 0, ""
    card = False

    def leave(**more):
        if p := at(SHUT, "不好"):
            tap(*p); wait(2)
        return dict(r, **more)
    for _ in range(16):
        k, t, at = see()
        if k in ("page", "pen"):
            return dict(r, end=k)
        if k == "bad":
            return leave(end=k, odd=t[:120])
        if k == "join":
            if r["join"] >= 3:
                break
            r["join"] += 1
            tap(*(at("參加") or JOIN_XY)); wait(5)
        elif k == "joined":                     # 這個視窗自己會消失;有 OK 就按
            r["joined"] = True
            if p := at("OK", SHUT):
                tap(*p)
            wait(2.5)
        elif k == "won":
            r["got"] += [t] if t not in r["got"] else []
            tap(*(at(TAKE, "OK") or PRIZE_XY)); wait(3)
        elif k == "none":
            r["none"] = True
            tap(*(at(SHUT, "OK", TAKE) or PRIZE_XY)); wait(2.5)
        elif k == "card":
            p = at(TAKE) or (CARD_XY if claiming else None)
            if card or not p:
                return leave(end=k)
            card = True
            tap(*p); wait(4)
        elif p := at("OK"):                     # 通訊失敗之類只有 OK 的通知
            tap(*p); wait(2.5)
        else:                                   # 還在換畫面、還在載入
            blank += 1
            if blank >= 4:
                return leave(odd=t[:120] or "認不得的畫面")
            wait(2)
    return leave(odd=f"一直停在同一個視窗({k})")


def prize(t):
    """得到獎品的視窗文字 → 獎品名。"""
    return " ".join(re.sub(rf"獲得了|恭喜您?|中獎了|{TAKE}|[|!！。:：【】]", " ", t).split())[:30] or "獎品"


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
    import event_plan, pen_label
    C, cv2, now = H.C, H.C.cv2, dt.datetime.now()
    C.adb("connect", C.DEVICE)
    C.TPL_TAB, C.TPL_NO, C.TPL_PANEL = (C.imread(os.path.join(C.TPL, f)) for f in ("tab_pen.png", "btn_no.png", "panel_time.png"))
    shot = lambda img, n: C.imwrite(os.path.join(HERE, "captures", f"event_{acc}_{n}.png"), img)
    base, step = {}, [0]

    def title():
        """遊戲有更新數據會自己退回標題畫面(1/1 換月時遇過,換活動時也可能)→ 點回小屋;不是這種情形 → False。"""
        import game_guard
        img = H.screen()
        return bool(game_guard.on_title(img) or (C.popup(img) or ("",))[0] == "data") and game_guard.enter(money)[0]

    def board(redraw=False, shut=()):
        """回到乾淨的小屋、讀看板 → (看板的字, (數字, 單位) 或 None)。shut = 卡片還開著時「關閉」可能的位置。"""
        if redraw:
            C.goto_tab("plaza")                 # 換頁再回來,看板才會重畫
        for xy in (None, *shut):
            if xy:
                C.tap(*xy); time.sleep(1.5)
            img = C.goto_tab("pen", 2 if base else 5)
            if img is not None and not dim(img):
                break
        else:
            if not title() or (img := C.goto_tab("pen")) is None:
                raise RuntimeError("回不到豬豬小屋" + ("(看板的視窗關不掉)" if base else ""))
        base["img"] = img
        t = pen_label.board(img)
        return t, event_plan.face(t)            # 「活動已報名 ×82」「活動已報名 4523.5kg」;預告的「還有 3 天」不算

    see = lambda: look(H, base["img"], lambda img: (step.__setitem__(0, step[0] + 1), shot(img, f"step{step[0]}")))

    s = dict(load().get(acc, {}), checked=now.strftime(FMT))
    kind, e = stage(s, now)
    todo = bool(kind) and not finished(s, kind, e)
    text, n = board(todo)
    s.update(board=text[:40], n=n)
    rounds = []
    while len(rounds) < 4:                      # 報名、領獎之後再點一次:確認成功、有沒有下一個獎
        C.tap(*BOARD); time.sleep(3)
        r = handle(see, C.tap, kind == "claim")
        rounds.append(r)
        if not r["end"] and title():            # 剛好退回標題 → 進來了,再點一次
            board()
            continue
        if r["end"] != "pen" or not (r["join"] or r["got"]) or kind == "open" and e.get("kind") in HAND:
            break
    if r["end"] == "page":
        if not (kind and e.get("kind") and s.get("page_of") == e["start"].strftime(FMT)):      # 官方頁有文字的活動,整頁讀過一次就好
            read_screen(H, s, now, shot)
            s["page_of"] = e["start"].strftime(FMT) if kind else None
        img = H.screen()
        if C.popup(img) is not None:
            C.dismiss(img)
        else:
            C.tap(*PAGE_X); time.sleep(1.2)
    text, n = board(shut=SHUT_XY if r["end"] == "card" else ())
    if text:
        s.update(board=text[:40], n=n)
    for x in settle(s, rounds, now, acc):
        print(x)
    save(acc, s)
    kind, e = stage(s, now)
    print("活動看板:" + (short(acc, now) or "現在沒有活動") + (f",看板 {n[0]:g}{n[1]}" if n else "") + (f"[{text[:30]}]" if text else ""))
    return 0


def dim(img):
    """跳出視窗時,後面的畫面會變暗(分頁列平常 124~130,變暗後約 76)。"""
    return img[150:260, 200:480].mean() < 105


def look(H, base, shot):
    """現在的畫面 → handle() 要的 (種類, 文字, at)。base = 點看板之前的乾淨小屋。"""
    C, img = H.C, H.screen()
    p = C.popup(img)
    if p and p[0] == "x":
        return "page", "", None
    shot(img)
    boxes, ok = H.ocr(img, POP), H.btn(img, "btn_ok")
    t = H.text_of(boxes)
    spots = lambda boxes: [(re.sub(r"\W", "", b[4]), b[0] + b[2] // 2, b[1] + b[3] // 2) for b in boxes]
    hit = spots(boxes)
    at = lambda *words: next(((x, y) for w in words for s, x, y in hit if re.fullmatch(w, s)), ok if "OK" in words else None)
    head = lambda i: C.cv2.resize(i[0:140], None, fx=.5, fy=.5, interpolation=C.cv2.INTER_AREA)
    if C.cv2.matchTemplate(head(img), head(base), C.cv2.TM_CCOEFF_NORMED)[0][0] < .8:
        return "", t, at                        # 最上面那列也被蓋住 = 公告頁還在載入(X 還沒出來),先等
    k = what(t)
    if not k:                                   # 賓果卡、集章卡:整張一起讀,那排鈕有時一個字都讀不到 → 單獨再讀一次
        hit += spots(H.ocr(img, CARD_ROW))
        if any(re.fullmatch(f"{SHUT}|{TAKE}|活動詳.", s) and CARD_ROW[1] <= y <= CARD_ROW[3] for s, _, y in hit):
            k = "card"
    if not k and not ok and p is None and C.pen_tab(img) and not dim(img):
        k = "pen"
    return k, t, at


def read_screen(H, s, now, shot):
    """公告頁開著:往下捲、讀字 → 日期、期間限定狩獵的預告、有沒有換內容(記進 s)。"""
    C, prev, page, whole = H.C, None, "", []
    for i in range(9):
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
    for h in note_hunts(s, hunts(page, now), now):
        print(f"自動:看板預告 {h['from'][5:]} ~ {h['to'][5:]} 期間限定狩獵(抓得到 {h['year']} 年的月限定豬),活動券先留著")
    if difflib.SequenceMatcher(None, page[:600], s.get("page") or "").ratio() < 0.7:      # 換了內容(同一頁每天讀到的字差一點點)
        s["page"], s["news"] = page[:600], now.strftime(FMT)
        shot(C.np.hstack(whole[:4]), "board")
    for k, v in zip(("start", "end", "claim_from", "claim_to"), periods(page, now)):
        if v:
            s[k] = v


def settle(s, rounds, now, acc=""):
    """點完看板 → 記下報名、領獎的結果(改 s)。回傳要印的行。"""
    out, (kind, e) = [], stage(s, now)
    joined, got, none = any(r["joined"] for r in rounds), [t for r in rounds for t in r["got"]], any(r["none"] for r in rounds)
    pressed, end = sum(r["join"] for r in rounds), rounds[-1]["end"]
    face = s.get("board") or ""
    ahead = bool(re.search("即將|還有", face))     # 看板還是預告(「活動即將開始 還有 N 天」)
    signed = joined or "已報" in face or end in ("page", "card") and not rounds[-1]["join"] and not ahead      # 報名過的才會直接開公告頁 / 卡片
    if kind == "open" and not pressed and not joined and now - e["start"] < dt.timedelta(minutes=30) and "已報" not in face:
        signed = None                           # 剛開始的半小時:看板可能還沒換掉預告 → 下一輪再確認
    odd = next((r["odd"] for r in rounds if r["odd"]), "")
    if got:
        out.append(f"自動:領取活動獎勵({'、'.join(map(prize, got))})")
        s["got"] = [x[:150] for x in got]
    if pressed and signed:
        out.append("自動:報名活動" + (f"({e.get('kind') or ''}活動,到 {e['end']:%m-%d %H:%M};之後出的貨都算)" if kind == "open" else ""))
    s["odd"] = odd
    had = s.get("asked") if isinstance(s.get("asked"), list) else []
    if not kind or finished(s, kind, e):
        key = f"bad {now:%G-W%V}"               # 活動之間也可能有獎(周年、春節結束後的第二次領獎);要填寄送資料的程式不填 → 一週最多叫一次
        if end == "bad" and key not in had:
            s["asked"] = had[-5:] + [key]
            out.append(f"需要AI:活動看板跳出要填資料或要花錢的視窗({odd[:60]};截圖 captures\\event_{acc}_step*.png;照 rules_full.md「活動看板」做)")
        return out
    if signed if kind == "open" else got or none:
        s["joined" if kind == "open" else "claimed"] = e["start"].strftime(FMT)
        if kind == "open":
            s["joined_at"] = now.strftime(FMT)  # 之後出的貨才算(event_plan.py 從這裡開始數)
        s["tries"] = {}
        return out
    if kind == "open" and signed is None:
        return out
    k = tries(s, kind, e) + 1
    s["tries"] = {mark(kind, e): k}
    name, last = ("活動報名", e["end"]) if kind == "open" else ("領活動獎勵", e["claim_to"])
    out.append(f"{name}沒成功(第 {k} 次;{odd or end or '沒跳出視窗'};截圖 captures\\event_{acc}_step*.png)")
    key = f"{mark(kind, e)} {now:%m-%d}"
    if k >= TRIES and key not in had:           # 一天最多叫醒一次
        s["asked"] = had[-5:] + [key]
        out.append(f"需要AI:{name}連續 {k} 次沒成功({odd or end or '沒跳出視窗'}),{last:%m-%d %H:%M} 前要做好(小屋看板 {BOARD};照 rules_full.md「活動看板」做)")
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    money = "money" in sys.argv[1:]
    acc = "money" if money else "blue"
    if "--due" in sys.argv:
        print("DUE=%d" % due(load().get(acc, {})))
        return 0
    if "--done" in sys.argv:                    # 人或 AI 自己報名 / 領完了 → 記下來,這一場不再試
        now, s = dt.datetime.now(), load().get(acc, {})
        kind, e = stage(s, now)
        if not kind:
            sys.exit("現在沒有在報名或領獎的活動")
        save(acc, dict(s, **{"joined" if kind == "open" else "claimed": e["start"].strftime(FMT)}, tries={}))
        print(short(acc, now))
        return 0
    if "--hunt" in sys.argv:
        if "off" in sys.argv:                   # 其實沒有開 → 拿掉(不然配種會一直停著)
            [save(who, dict(load().get(who, {}), hunts=[])) for who in ("blue", "money")]
            print("期間限定狩獵:", limited())
            return 0
        a, b, y = sys.argv[sys.argv.index("--hunt") + 1:][:3]
        if not (when(a) and when(b) and when(a) < when(b)):
            sys.exit("時間要寫成 2027-01-01 12:00")
        for who in ("blue", "money"):           # 兩個帳號都改:limited 是哪個讀到都算
            save(who, dict(load().get(who, {}), hunts=[{"from": a, "to": b, "year": int(y)}]))
        print("期間限定狩獵:", limited())
        return 0
    import gamelock
    lock, text = os.path.join(HERE, "busy_money.lock" if money else "busy.lock"), "活動看板(自動)"
    mine = "--in-lock" not in sys.argv
    if mine and (who := gamelock.take(lock, text, wait=300)):
        print("遊戲被占用:", who)
        return 1
    try:
        return run(money)
    except Exception as e:                      # noqa: BLE001  沒做完也要記,才會算次數
        now, s = dt.datetime.now(), dict(load().get(acc, {}), board="")      # 看板的字是上次讀的,不能當成已報名
        for x in settle(s, [dict(end="", join=0, joined=False, got=[], none=False, odd=str(e)[:80])], now, acc):
            print(x)
        save(acc, dict(s, checked=now.strftime(FMT)))
        print(("需要AI:" if "回不到" in str(e) else "") + f"活動看板失敗:{str(e)[:120]}")      # hourly.py 會先自己試著回小屋,回不去才叫醒 AI
        return 2
    finally:
        if mine:
            gamelock.drop(lock, text)


if __name__ == "__main__":
    sys.exit(main())

r"""拍賣場找「快結束、拿得到小章或體重特別重」的小豬(使用者自己的帳號拚大小獎章用;2026-12-26)。只看不出價。

用法(遊戲資料夾):
    python auction_weight.py                     找剩餘 1 小時內、小章機率 98% 以上或 > 41kg 的,只印出來
    python auction_weight.py --notify            排程用:有新找到的才傳通知到手機(notify.py,Telegram),同一隻只報一次
    選項: --chance 98                            小章:只餵最低次數,長成後有這個 % 以上的機會拿到(每種豬的標準不同,medal_odds.py)
          --high 41  --hours 1                   大章:小豬大於幾公斤(不含剛好等於);剩幾小時內
          --account money|blue                   只用這個帳號看(預設兩台都看再合併)
          --wait 30                              在巡場就等,最多等幾分鐘
排程:工作排程器「養豬場 拍賣體重」每小時 :45,`pythonw auction_weight.py --notify`。
重要:拍賣列表只會列出「看的那個帳號圖鑑已收錄」的品種(2026-12-26 實測:兩台列表 73 / 86 種,全在各自圖鑑裡)
     → 兩台都看再合併。兩台都沒收錄的品種還是看不到。使用者自己沒收錄的在他的拍賣也搜尋不到
     (使用者 2026-12-26 確認)→ 不放進提醒,只寫幾隻沒列;名單是 my_codex.json,每次檢查前從使用者的資料庫更新,日報再對一次圖鑑網站(codex_web_sync.py)。
     使用者已經有章的也不提醒(2026-12-28 要求):大的看大章、小的看小章,分開算;同一份名單,只寫進 log。
     小章 2026-12-29 從「< 23kg」改成看機率(使用者要求):每種豬上限不同,< 23kg 會漏掉 24~28kg 也穩拿的,也會報到拿不到的。
     沒有小章標準的品種(1000 號以後的活動豬,由伺服器決定)算不出機率 → 不列。大章照舊看 > 41kg。
運作:
  1. 等這台沒人用(lock 不在、離下一輪巡場還有 MARGIN 分鐘以上),建 lock。兩台同時進行。
  2. 養殖中心 → 拍賣 → 尋找(不設條件)→ 點「期限↑」變成快結束的在前 → 往下捲,
     每捲一次讀一次記憶體(格式見 auction_species.py;遊戲畫面不顯示品種,記憶體才有)。
     列表文字是累加的:每捲約 3 次載入 30 筆,記憶體出現一整塊「從第一筆到目前」(30→60→90…),約 2 秒後就消失,
     所以要讀得快(平行讀,約 1.3 秒)。抓到一整塊、最後一筆剩餘超過要的時間才算看完,這樣不會漏,也不會混到上次的殘留。
     打開拍賣時可能先跳出這個帳號的競拍結果(「競拍成功」,2026-12-26 21:45 兩台都被它擋住,巡場跟著卡住)→ 先按 OK 關完。
  3. 關掉拍賣、回小屋、還 lock。
  為什麼 :45:巡場 48 分鐘一輪(patrol_times.py),四次裡有三次兩台都閒著;另外那次(00:45、04:45…)要等約 5~15 分鐘才看得成;
  --notify 多看 SLACK 分鐘(剩 95 分內):等待那段時間會結束的,前一次就先報,使用者也至少有約 15 分鐘出價。
結果:auction_weight.json(最近一次 + 報過的)、logs\auction_weight.log。結束代碼 0 = 至少一台看完,1 = 兩台都沒看成。
"""
import argparse, datetime as dt, json, os, subprocess, sys, threading, time

import game_guard
import patrol_times

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "auction_weight.json")
MINE = os.path.join(HERE, "my_codex.json")      # 使用者自己的圖鑑(codex_web_sync.py 更新):{"date", "miss": [沒登錄的 pNo], "s": [已有小章的], "l": [已有大章的]}
LOG = os.path.join(HERE, "logs", "auction_weight.log")
LOG_KEEP = 400000                       # log 超過這麼多位元組就只留後半
PY = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python312", "python.exe")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOCK_TEXT = "拍賣體重(自動)"
ACCOUNTS = {"money": dict(dev="127.0.0.1:16416", lock="busy_money.lock", name="賺錢號"),
            "blue": dict(dev="127.0.0.1:16384", lock="busy.lock", name="BLUE")}
MARGIN = 3                              # 分鐘:離下一輪巡場(patrol_times.py)不到這麼久就先不看(看一次約 1 分鐘),不然巡場要等它
SLACK = 35                              # 分鐘:見檔頭「為什麼 :45」;要比 hourly.py 的 STAY_MIN 多 20 以上(selftest 會檢查)
FAIL_NOTE = 3                           # 連續幾次兩台都沒看成才通知(小失敗不吵)
TOO_LATE = 4                            # 分鐘:剩不到這麼久的不報(手機約 3 分鐘後才響,來不及出價;12-28 20:47 報了 20:46:32 結標的)
PAGE = 30                               # 伺服器一頁幾筆
SCAN_LIMIT = 150                        # 秒:超過就停,不拖到巡場
SEARCH_BOX = (60, 870, 840, 1090)       # 搜尋頁的 5 個條件勾選框(都沒勾才對得上樣板)
OK_BOX = (330, 1150, 570, 1270)         # 競拍結果視窗的 OK
OK_MAX = 10                             # 結果視窗最多連關幾個
DUE_BTN = (330, 440, 568, 512)          # 列表頁中間的「期限」鈕;樣板是點過之後的「期限↓」


def ends_at(r):
    """這筆拍賣的截止時間(台灣時間)。記憶體裡是 UTC、精確到秒;顯示時一律寫到秒(使用者 2026-12-28 要求)。"""
    return dt.datetime.strptime(r["limit"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone()


def left(r):
    """這筆拍賣還剩幾小時。"""
    return (ends_at(r) - dt.datetime.now(dt.timezone.utc)).total_seconds() / 3600


def key(r):
    """一筆拍賣的唯一代號。編號 no 是每個賣家自己數的,不同賣家會重複(2026-12-27 以前只用 no,合併時會少豬、可能漏報)。"""
    return f"{r['owner']}-{r['no']}"


def whole(blk, newest=False):
    """是不是一塊沒缺頭缺尾、照期限由近到遠排的列表(伺服器一頁 30 筆)。newest:由遠到近(剛上架的在前)。"""
    ends = [r["limit"] for r in blk]
    return len(blk) >= PAGE and len(blk) % PAGE == 0 and ends == sorted(ends, reverse=newest)


def read_blocks(p, rec_re):
    """記憶體裡的拍賣紀錄,連在一起的歸成一塊:[[紀錄, …], …]。只讀。"""
    from concurrent.futures import ThreadPoolExecutor
    from mumu_mem import read
    from mumu_dev import heap_regions
    with ThreadPoolExecutor(6) as ex:
        parts = list(ex.map(lambda se: read(p, se[0], se[1] - se[0]), heap_regions(p)))
    blocks = []
    for d in parts:
        last = None
        for m in rec_re.finditer(d) if b"&" in d else ():
            no, price, weight, limit, owner, rare, _, food, _, sex, oname, _, _, cnt, btype = (x.decode("utf-8", "replace") for x in m.groups())
            r = dict(no=no, price=int(price), weight=float(weight), limit=limit, rare=int(rare), food=food, sex=sex,
                     owner=owner, oname=oname, bidcount=int(cnt), bType=int(btype))
            if last is not None and m.start() - last <= 2:      # 兩筆之間只隔一個 &
                blocks[-1].append(r)
            else:
                blocks.append([r])
            last = m.end()
    return blocks


# ---------- 看一台(子程序:--scan 帳號;mumu_mem 在 import 時就決定連哪台) ----------
def scan(who, hours, newest=False):
    """newest=False:剩餘 hours 小時內的(期限由近到遠)。newest=True:最近 hours 小時內上架的(auction_mine.py 用;
    按「尋找」後的預設順序就是剛上架的在前,2026-12-27 實測,所以不用點排序)。"""
    acc = ACCOUNTS[who]
    os.environ["MUMU_DEV"] = acc["dev"]
    import cv2
    import clean as C
    import auction_species as A
    from mumu_mem import pid
    for k, f in (("TPL_TAB", "tab_pen.png"), ("TPL_NO", "btn_no.png"), ("TPL_PANEL", "panel_time.png")):
        setattr(C, k, C.imread(os.path.join(C.TPL, f)))
    t0 = time.time()

    def same(box, tpl):
        """畫面這一塊和樣板像不像(-1~1)。"""
        img = C.screen()
        if img is None:
            return -1.0
        x0, y0, x1, y1 = box
        area = cv2.copyMakeBorder(img[y0:y1, x0:x1], 6, 6, 6, 6, cv2.BORDER_REPLICATE)
        return cv2.minMaxLoc(cv2.matchTemplate(area, C.imread(os.path.join(C.TPL, tpl)), cv2.TM_CCOEFF_NORMED))[1]

    def wait_for(box, tpl, sec=8, need=0.95):
        end = time.time() + sec
        while time.time() < end:
            if same(box, tpl) >= need:
                return True
            time.sleep(0.5)
        return False

    def fail(msg):
        img = C.screen()
        if img is not None:
            C.imwrite(os.path.join(HERE, "captures", f"auction_weight_{who}.png"), img)
        raise RuntimeError(f"{msg}(截圖 captures\\auction_weight_{who}.png)")

    def open_search():
        """養殖中心 → 拍賣,等到搜尋頁出現。先跳出來的競拍結果按 OK 關掉
        (這時還沒點任何一隻豬,有 OK 的只會是通知,不會變成出價)。
        按 OK 之後遊戲會自己跳到豬豬廣場(得標的豬在那裡等進貨)→ 要從養殖中心重走一次;
        12-27 12:45、12-28 22:45 都是停在廣場等搜尋頁而漏看。"""
        for _ in range(OK_MAX + 1):
            C.tap(110, 204)                         # 養殖中心
            time.sleep(2)
            C.tap(450, 520)                         # 拍賣
            end, ready, won = time.time() + 8, 0, False
            while time.time() < end and not won:
                ready = ready + 1 if same(SEARCH_BOX, "auction_search.png") >= 0.95 else 0
                if ready == 2:                      # 連續兩次才算:結果視窗可能晚一點才跳
                    return True
                if same(OK_BOX, "auction_ok.png") >= 0.95:
                    C.imwrite(os.path.join(HERE, "captures", f"auction_result_{who}.png"), C.screen())
                    C.tap(*C.WON_OK)
                    results.append(time.strftime("%H:%M:%S"))
                    won = True
                    time.sleep(1.5)
                time.sleep(0.5)
            if not won:
                return False
        return False

    if C.goto_tab("pen") is None:
        fail("回不到小屋,畫面被擋住或遊戲沒開")
    results = []                                    # 關掉幾個競拍結果視窗
    try:
        if not open_search():
            fail("沒看到拍賣搜尋頁,或有條件被勾起來")
        C.tap(450, 1180)                            # 尋找
        time.sleep(3)
        for _ in range(0 if newest else 2):
            C.tap(450, 475)                         # 期限↑ → 快結束的在前(按鈕變成 期限↓)
            if wait_for(DUE_BTN, "auction_due_asc.png", 5, 0.97):
                break
        else:
            if not newest:
                fail("點「期限」後沒有變成快結束的在前")
        time.sleep(0.5)
        p = pid()
        seen, sizes, full, top = {}, [], None, ""     # seen:key(r) → 紀錄(沒抓到完整一塊時的備用);sizes:每次讀到最大的一塊幾筆
        while full is None and time.time() - t0 < SCAN_LIMIT:
            blocks = read_blocks(p, A.REC_RE)
            sizes.append(max(map(len, blocks), default=0))
            if newest:                              # 剛上架的在前:開頭要是這次看到最新的那筆,才不會拿到幾分鐘前搜尋留下的舊列表
                top = max([top] + [blk[0]["limit"] for blk in blocks if len(blk) >= PAGE])
            for blk in blocks:
                if newest and whole(blk, True) and blk[0]["limit"] == top and left(blk[-1]) < 24 - hours:
                    full = blk
                    break
                if not newest and whole(blk) and left(blk[-1]) > hours:
                    full = blk
                    break
                for r in blk:
                    old = seen.get(key(r))
                    if old is None or (r["bidcount"], r["price"]) > (old["bidcount"], old["price"]):
                        seen[key(r)] = r
            if full is None:
                C.adb("shell", "input", "swipe", "450", "1100", "450", "500", "300")
                time.sleep(0.5)
        lo, hi = (24 - hours, 24.1) if newest else (0, hours)
        recs = [dict(r, left_h=round(left(r), 3)) for r in (full or seen.values()) if lo < left(r) <= hi]
        if not recs:
            fail(f"最近 {hours:g} 小時上架的一筆都沒讀到" if newest else "期限排序後一筆一小時內的都沒讀到")
        return dict(records=recs, complete=full is not None, reach_h=(min if newest else max)(r["left_h"] for r in recs), sizes=sizes, results=len(results),
                    sec=round(time.time() - t0, 1))
    finally:
        C.tap(746, 318)                             # 關閉拍賣
        time.sleep(1.2)
        if C.goto_tab("pen") is None:               # 不丟例外:已經看到的結果還是要報
            img = C.screen()
            if img is not None:
                C.imwrite(os.path.join(HERE, "captures", f"auction_stuck_{who}.png"), img)
            print("STUCK")


# ---------- 主程式 ----------
def lock_busy(path):
    try:
        return time.time() - os.path.getmtime(path) < 30 * 60       # 超過 30 分鐘是殘留檔(同 hourly.py)
    except OSError:
        return False


def take_lock(path):
    if lock_busy(path):
        return False
    try:
        if os.path.exists(path):
            os.remove(path)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(LOCK_TEXT)
    return True


def drop_lock(path):
    """只刪自己的。"""
    try:
        if open(path, encoding="utf-8").read().strip() == LOCK_TEXT:
            os.remove(path)
    except OSError:
        pass


def run_scan(who, hours, newest=False):
    """回傳 (結果 dict, None) 或 (None, 原因)。"""
    r = subprocess.run([PY, os.path.abspath(__file__), "--scan", who, "--hours", str(hours)] + ["--newest"] * newest, cwd=HERE,
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=SCAN_LIMIT + 90,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    out = r.stdout.decode("utf-8", "replace")
    if "STUCK" in out.splitlines():
        print(f"⚠ {ACCOUNTS[who]['name']} 看完回不到小屋,下一輪巡場會被擋住(截圖 captures\\auction_stuck_{who}.png)")
    line = next((x for x in out.splitlines() if x.startswith("RESULT ")), None)
    if r.returncode == 0 and line:
        return json.loads(line[7:]), None
    err = (r.stderr.decode("utf-8", "replace") or out).strip().splitlines()
    return None, (err[-1] if err else f"結束代碼 {r.returncode}")


def names():
    """pNo → (名字, 顏色, 要不要放牧),圖鑑 1-6 卷 + 活動豬 + 圖鑑網站(較舊的活動豬只有那裡有)。"""
    d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8-sig"))
    out = {r[0]: (r[1], r[12], str(r[6]) == "1") for r in d["pigs"]}
    try:
        import event_pigs
        for r in event_pigs.rows():
            out.setdefault(r["pNo"], (r["name"], r["color"], bool(r["isExer"])))
        import medal_odds
        for no, p in medal_odds.site().items():
            out.setdefault(no, (p["name"], {"其他": "特別", "粉": "粉紅"}.get(p["color"], p["color"] + "色"), p["graze"]))
    except Exception as e:                          # noqa: BLE001  活動豬資料壞了還是要能回報
        print(f"活動豬名單讀不到:{e}")
    return out


def load(path):
    try:
        return json.load(open(path, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def pick(records, need, high):
    """拿得到小章(只餵最低次數,機率 ≥ need%)或體重 > high 的,加上顯示用欄位,快結束的在前。
    畫面體重 = 記憶體體重 + 22(四捨五入到 0.1)。兩種都符合的豬(小章上限很高的品種)各列一次。"""
    import medal_odds
    from auction_species import WEIGHT_OFFSET, FOOD
    nm, rows, mine = names(), [], load(MINE)
    for r in records:
        no, kg = r["bType"], round(r["weight"] + WEIGHT_OFFSET, 1)
        pct, top = medal_odds.chance(no, kg)
        end = ends_at(r)
        name, color, graze = nm.get(no, (f"沒資料的品種 #{no}", "", False))
        for size, ok, mark in (("小", pct is not None and pct >= need, "s"), ("大", kg > high, "l")):
            if not ok:
                continue
            rows.append(dict(key=key(r) + ("" if size == "大" else "-小"), size=size, kg=kg, name=name, pNo=no, rare=r["rare"], color=color,
                             own=no not in mine.get("miss", []), medal=no in mine.get(mark, []), sex="♂" if r["sex"] == "0" else "♀", food=FOOD.get(r["food"], r["food"]), graze=graze,
                             price=r["price"], bids=r["bidcount"], seller=r["oname"], end=end.strftime("%H:%M:%S"), end_ts=end.timestamp(),
                             odds=f"小章 ≤{top:g}kg,{medal_odds.meals_text(no)},機會 {int(pct)}%" if size == "小" else medal_odds.big_text(no, kg)))
    return sorted(rows, key=lambda x: x["end_ts"])


def text(x):
    return (f"{x['end']} 結束(剩 {max(0, x['end_ts'] - time.time()) / 60:.0f} 分)|{x['kg']:.1f}kg {x['name']} {x['sex']}|★{x['rare']} {x['color']}|{x['food']}{'、要放牧' if x['graze'] else ''}"
            f"|{x['price']}pt({x['bids']} 標)|{x['seller']}" + (f"|{x['odds']}" if x["odds"] else "") + ("" if x["own"] else "|⚠ 你還沒登錄,搜尋不到") + (f"|已有{x['size']}章" if x["medal"] else ""))


def card(x):
    """通知裡的一隻:一行一個重點,手機一行放得下。不寫「剩幾分」(看到時早就過了)。
    出品者要寫:使用者 2026-12-26 說方便找。"""
    import html
    return (f"<b>{html.escape(x['name'], quote=False)} {x['sex']} {x['kg']:.1f}kg</b><br>"
            f"⏰ <b>{x['end']}</b> 結束<br>"
            f"💰 {x['price']}pt" + (f"(出價 {x['bids']} 次)" if x["bids"] else "(沒人出價)") + "<br>"
            + (f"🏅 {x['odds']}<br>" if x["odds"] else "") +
            f"🔍 ★{x['rare']} {x['color']}・{x['food']}" + ("・要放牧" if x["graze"] else "") + "<br>"
            f"👤 {html.escape(x['seller'], quote=False)}")


def report(rows, a, missed=(), hidden=0):
    """通知的標題和內文(HTML)。2026-12-26 使用者要求改得好讀:一隻一塊,0 隻的不寫。"""
    parts, count = [], []
    for s, icon, limit in (("小", "🔹", f"小章機會 {a.chance:g}% 以上"), ("大", "🔶", f"大於 {a.high:g}kg")):
        n = [x for x in rows if x["size"] == s]
        if n:
            count.append(f"{s}豬 {len(n)} 隻")
            parts.append(f"{icon} <b>{s}豬({limit})</b>")
            parts += [card(x) for x in n]
    tail = ["找法:選顏色和星數 → 尋找 → 點「期限↑」→ 對體重"]
    if missed:
        tail.append(f"⚠️ 這次{'、'.join(missed)}沒看成,可能有漏")
    if hidden:
        tail.append(f"另有 {hidden} 隻你還沒登錄,沒列(名單 {load(MINE).get('date', '?')[5:].replace('-', '/')})")
    first = rows[0]
    title = f"🐷 {'、'.join(count)}|{'最早 ' if len(rows) > 1 else ''}{first['end']} {first['name']} {first['kg']:.1f}kg"
    return title, "<br><br>".join(parts + ["<br>".join(tail)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chance", type=float, default=98)
    ap.add_argument("--high", type=float, default=41)
    ap.add_argument("--hours", type=float, default=1)
    ap.add_argument("--account", choices=list(ACCOUNTS))
    ap.add_argument("--wait", type=float, default=30)
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--scan", choices=list(ACCOUNTS), help=argparse.SUPPRESS)
    ap.add_argument("--newest", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    os.chdir(HERE)
    if a.scan:
        print("RESULT " + json.dumps(scan(a.scan, a.hours, a.newest), ensure_ascii=False))
        return 0
    if sys.stdout is None or a.notify:              # 排程用 pythonw 跑,沒有主控台
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        if os.path.exists(LOG) and os.path.getsize(LOG) > LOG_KEEP:
            old = open(LOG, encoding="utf-8", errors="replace").read()
            open(LOG, "w", encoding="utf-8").write(old[len(old) // 2:])
        sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8", buffering=1)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
    hours = a.hours + (SLACK / 60 if a.notify else 0)
    print(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} 拍賣體重(小章機會 {a.chance:g}% 以上 或 >{a.high:g}kg,{hours * 60:.0f} 分鐘內)")

    todo = [a.account] if a.account else list(ACCOUNTS)
    end, got = time.time() + a.wait * 60, {}

    def watch(who):
        """等這台有空 → 看一次,沒看成再看一次。got[who] = 結果或 None。"""
        acc = ACCOUNTS[who]
        if since := game_guard.store_pending(who):
            print(f"{acc['name']} 等使用者更新遊戲({since} 起),這次只看另一台")
            return
        path = os.path.join(HERE, acc["lock"])
        for again in (",再看一次", ""):
            while not patrol_times.clear(who, MARGIN) or not take_lock(path):
                if time.time() > end:
                    print(f"{acc['name']} 一直在忙,這次沒看")
                    return
                time.sleep(10)
            try:
                res, why = run_scan(who, hours)
            except subprocess.TimeoutExpired:
                res, why = None, "看太久,停掉了"
            finally:
                drop_lock(path)
            if res is not None:
                break
            print(f"{acc['name']} 沒看成:{why}{again}")
        else:
            return
        got[who] = res
        print(f"{acc['name']}:{len(res['records'])} 筆({res['sec']} 秒,每次讀到最大一塊 {res['sizes']})"
              + (f";先關掉 {res['results']} 個競拍結果視窗" if res.get("results") else "")
              + ("" if res["complete"] else f";沒抓到完整列表,可能有漏(讀到剩 {res['reach_h'] * 60:.0f} 分鐘)"))

    threads = [threading.Thread(target=watch, args=(w,)) for w in todo]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    old = load(OUT)
    if not got:
        fails = old.get("fails", 0) + 1
        print(f"兩台都沒看成(連續 {fails} 次)")
        if a.notify:
            json.dump(dict(old, fails=fails), open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            if fails == FAIL_NOTE:
                import notify
                notify.send(f"⚠️ 拍賣|連續 {fails} 次沒看成", "兩台模擬器都沒辦法看拍賣,原因看 logs\\auction_weight.log")
        return 1

    merged = {}
    for r in (r for res in got.values() for r in res["records"]):
        o = merged.get(key(r))
        if o is None or (r["bidcount"], r["price"]) > (o["bidcount"], o["price"]):
            merged[key(r)] = r
    try:
        import codex_web_sync
        print(codex_web_sync.pull())                # 使用者剛在網站勾的章,這次就算數(不用 AI)
    except Exception as e:                          # noqa: BLE001  名單舊一點沒關係,通知不能停
        print(f"使用者名單沒更新:{type(e).__name__}")
    rows = pick(merged.values(), a.chance, a.high)
    missed = [ACCOUNTS[w]["name"] for w in todo if w not in got or not got[w]["complete"]]
    # 報過的留到結標後 1 小時:看的途中剛好結標,以前會從名單消失 → 又被當成新的再報一次
    told = {k: v for k, v in old.get("told", {}).items() if v > time.time() - 3600}
    new = [x for x in rows if x["key"] not in told and x["own"] and not x["medal"] and x["end_ts"] > time.time() + TOO_LATE * 60]
    hidden, medal = sum(not x["own"] for x in rows), sum(x["medal"] for x in rows)
    print(f"合併 {len(merged)} 筆,符合 {len(rows)} 隻" + (f",新的 {len(new)} 隻" if a.notify else "")
          + (f",{hidden} 隻是使用者沒登錄的" if hidden else "") + (f",{medal} 隻使用者已經有章" if medal else ""))
    for x in rows:
        print("  " + x["size"] + " " + text(x) + ("(報過)" if a.notify and x["key"] in told else ""))
    if a.notify:
        if new:
            import notify
            notify.send(*report(new, a, missed, hidden), until=max(x["end_ts"] for x in new))
            print("已送通知")
        told.update({x["key"]: x["end_ts"] for x in new})
        json.dump(dict(time=time.strftime("%Y-%m-%d %H:%M"), seen=len(merged), missed=missed, fails=0, rows=rows, told=told),
                  open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())

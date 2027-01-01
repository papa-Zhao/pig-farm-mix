"""巡場的例行動作(2026-12-09,為了省 AI token):自動 出貨【可出貨】的豬、照共用規則餵【可餵】的豬,印出精簡摘要。
AI 巡場一開始跑它;只有它印出「需要AI」的事才要看畫面處理。

用法(在遊戲資料夾):
    BLUE:   python routine.py
    賺錢號: $env:MUMU_DEV='127.0.0.1:16416'; python routine.py
    --dry-run   只印會做什麼,不點
    --no-ship / --no-feed

規則(同 shared_rules.md):
- 病豬(記憶體貼圖/nType = 901)→ 2026-12-09 起直接自動出貨(會傳染),失敗才交給 AI;不打疫苗(使用者決定)。
- 疫苗:記憶體 status=1 = 已打;現況每頭印 疫苗✓/✗ 和位置,AI 不用開面板看針筒標記。
- 出貨:記憶體顯示 nType == bType 的豬;state 檔裡 parent_for 有值的(配種用)不出貨。
- 餵食:只餵【可餵】的,照飼料價格低 → 高的順序餵,每餵一頭重讀記憶體;看整欄誰吃到(被搶吃會寫出來)。不挑食 → 雜糧。挑食 → 已達最少餵食次數就不餵;喜歡的食物還有沒吃過的先餵(便宜的先),
  都吃過就餵最便宜的喜歡食物。挑食豬絕不給雜糧。
  例外(2026-12-22):伊比利亞豬(橡子餵食)會搶吃雜糧而養成失敗 → 一餓就最先餵橡子,達標後也繼續餵(見 GUARD)。
  例外(2026-12-29):要體重的先餵;300pt 以上的飼料,落點或牠旁邊 160px 內有別隻醒著又餓的 → 先餵別隻,都餵不了最多等 1 分鐘(見 next_to_feed)。
- 對話框只點 好(餵食確認)/ 出貨流程的固定按鈕;看到不認得的畫面就停下,存截圖,印「需要AI」。
結束代碼:0 = 正常(可能有「需要AI」行);2 = 畫面不對/讀記憶體失敗,AI 要看截圖。
"""
import argparse, datetime as dt, json, os, struct, sys, time
import cv2

import clean as C                       # 同一套 ADB / 截圖 / 小屋判斷(讀 MUMU_DEV)
import mumu_pig_state as M
import pasture as R
import soft_retry
import bubble_log
import feed10
import grow_weight
import weekly_goal
import old_pig
import game_layout
import mumu_mem
from mumu_mem import read, IS_BLUE

HERE = C.HERE
STATE = os.path.join(HERE, "farm_state.json" if IS_BLUE else "money_state.json")
if not IS_BLUE:
    old_pig.STATE = os.path.join(HERE, "old_pig_state_money.json")      # 兩個帳號的巡場可能同時在跑,各記各的
SHOT = os.path.join(HERE, "captures", "routine_ai.png" if IS_BLUE else "routine_money.png")
FOOD_X = {"雜糧": 55, "素食MIX": 168, "紅薯": 280, "玉米": 392, "草本飼料": 505, "橡子": 617, "高級MIX": 730, "松露": 842}
PRICE = {"雜糧": 0, "素食MIX": 100, "紅薯": 100, "玉米": 300, "草本飼料": 400, "橡子": 400, "高級MIX": 800, "松露": 1000}
FOOD_Y, FOOD_DROP = 1380, (450, 800)
TRUCK, SHIP_BTN, SHIP_CLOSE, SHIP_OK = (720, 440), (390, 990), (450, 890), (630, 1140)  # 390:廣場解鎖後的左鈕與單一置中鈕都點得到
RATE_X = (738, 463)                     # 出貨後偶爾跳的評價視窗
SICK = 901
TPL_TRUCK = None                        # templates\truck.png:小屋右上的卡車(出貨後開走,回來前不能再出貨)
RETRY = os.path.join(HERE, "ship_retry_ai.json" if IS_BLUE else "ship_retry_money.json")
RETRY_AI = 3                            # 同一頭連續幾次巡場出貨失敗才交給 AI
FEED_AI = 3                             # 同一頭連續幾輪餵不到(蓋住/沒人吃)才交給 AI(2026-12-15)
WAKE_MAX = 3                            # 有豬在睡/飼料被蓋住:切頁叫醒(wake_pen),一頭或一輪最多切幾次
PLAZA_AI = 2                           # 同一頭放進廣場連續失敗幾次才交給 AI(第 3 次失敗後改出貨)

LAST_GAIN = None                       # 最近一次出貨賺到的 pt(ship() 寫,feed10 對帳用)

out_lines, need_ai = [], []
DRY = False


def say(s):
    out_lines.append(s)
    print(s, flush=True)


def ai(s):
    need_ai.append(s)
    print("需要AI:" + s, flush=True)


def shot():
    img = C.screen()
    if img is not None:
        C.imwrite(SHOT, img)
    return img


TPL_YES = None


def yes_btn(img):
    """「好」按鈕(餵食確認框)的中心;沒有 → None。2026-12-09 實測:對話框出現時背景不會變暗,要用樣板找。"""
    if img is None:
        return None
    _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, TPL_YES, cv2.TM_CCOEFF_NORMED))
    return (loc[0] + TPL_YES.shape[1] // 2, loc[1] + TPL_YES.shape[0] // 2) if v >= 0.9 else None


def box_changed(before, after):
    """出貨對話框「要去哪裡呢?」會蓋住 出貨 鈕那一帶;拖曳前後那塊差很多 = 對話框出來了。"""
    if before is None or after is None:
        return False
    a = before[940:1040, 300:600].astype(int); b = after[940:1040, 300:600].astype(int)
    return abs(a - b).mean() > 25


TPL_SHIP = None
DIALOG_X = (738, 540)                   # 出貨視窗右上 X


def ship_dialog(img):
    """出貨視窗「要去哪裡呢?」的 出貨 鈕中心;沒有 → None。
    2026-12-16:只看畫面有沒有變(box_changed)會把豬資訊面板、「小豬不能出貨」當成出貨視窗,改用樣板認 出貨 鈕。"""
    global TPL_SHIP
    if img is None:
        return None
    if TPL_SHIP is None:
        TPL_SHIP = C.imread(os.path.join(C.TPL, "btn_ship.png"))
    _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[920:1070, 100:800], TPL_SHIP, cv2.TM_CCOEFF_NORMED))
    if v < 0.85:
        return None
    return (100 + loc[0] + TPL_SHIP.shape[1] // 2, 920 + loc[1] + TPL_SHIP.shape[0] // 2)


SETTLE_THR = 4.0                        # 縮小灰階後的平均差;小屋豬走動約 1~4,動畫/視窗切換遠大於此(待實測校正)
FRAME_DIR = os.path.join(HERE, "captures", "ship_frames")


def settle(min_w, max_w, tag=""):
    """點完按鈕後等畫面穩定:至少等 min_w 秒,之後每 0.6 秒截圖,連續 2 次差異 < SETTLE_THR 就回傳;
    最久 max_w 秒。每格存到 captures\\ship_frames 供之後校正門檻。回傳實際等待秒數。"""
    t0 = time.time()
    time.sleep(min_w)
    prev, calm = None, 0
    while time.time() - t0 < max_w:
        img = C.screen()
        if img is not None:
            small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (135, 240)).astype(int)
            try:
                os.makedirs(FRAME_DIR, exist_ok=True)
                # 2026-12-22:原本存全尺寸 PNG,8 天就 1.2GB → 縮一半存 JPG(查出貨過程夠看)
                cv2.imencode(".jpg", cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA),
                             [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tofile(
                    os.path.join(FRAME_DIR, f"{time.strftime('%m%d_%H%M%S')}_{tag}_{time.time() - t0:.1f}.jpg"))
            except Exception:
                pass
            if prev is not None:
                d = abs(small - prev).mean()
                calm = calm + 1 if d < SETTLE_THR else 0
                if calm >= 2:
                    break
            prev = small
        time.sleep(0.6)
    return time.time() - t0


FEEDING_RANCH = False                   # 正在放牧場餵食:to_pen 不要切回小屋


def close_left_open(img):
    """關掉自動配種中途停掉時留下、蓋住分頁的視窗:「小豬誕生」→ 收進等待進貨;「雄豬管理」→ 按 X。有關 → True。
    2026-12-28:以前只有 breed.py 自己會關,別支都切不回小屋,只能叫醒 AI(12-27 06:01、12-28 01:30)。"""
    import breed
    if breed.born(C, img):
        name = "小豬誕生"
        C.tap(*breed.BORN_WAIT)             # 右邊是競拍,不按
        time.sleep(2.5)
        C.tap(*breed.LIST_X)                # 選完會打開等待進貨清單
    elif breed.on_screen(C, img, "boar_list.png", (280, 310, 620, 430)):
        name = "雄豬管理"
        C.tap(*breed.LIST_X)                # 上面還蓋著資料視窗時,第一下先關掉那一層
    else:
        return False
    say(f"關掉留在畫面上的「{name}」")
    time.sleep(1.5)
    return True


def keep_fail_shot():
    """回不到小屋時留一份帶時間的截圖(SHOT 會被下一輪蓋掉),查原因用。"""
    try:
        import shutil
        shutil.copy(SHOT, os.path.join(os.path.dirname(SHOT), time.strftime("fail_%m%d_%H%M%S.png")))
    except OSError:
        pass


def to_pen(tries=3, ad_wait=90, late=True):
    """回到乾淨的豬豬小屋畫面(只關 不好 對話框 / 豬面板 / 自動配種的視窗;停在放牧場就點牌子回來)。成功回傳 True。
    2026-12-16:出貨後遊戲會跳「卡車回來之前放一下廣告」插頁(廣告被 DNS 封鎖,載不出來,卡車回來才自己消失)。
    試完還不在小屋分頁 → 最多再等 ad_wait 秒讓插頁自己消失,不要馬上當失敗叫醒 AI。
    late:最後一次看畫面才跳出通知 → 關掉再試一次(2026-12-29 19:21 放進廣場後,「等待進貨的小豬進貨成功了」晚幾秒才跳,被當成失敗)。"""
    closed = 0                          # 關留下的視窗不算在 tries 裡,最多 4 次
    moved = False                       # 有切頁 → 小屋剛重新載入,等豬都出現才能讀記憶體(2026-12-29 掃描變快,以前靠掃描慢撐過去)
    while tries > 0:
        tries -= 1
        img = shot()
        if img is None:
            return False
        p = C.popup(img)
        # 活動公告頁(全螢幕,不在小屋分頁):先按 X 關掉。
        # 2026-12-22:停在廣場時的「租借的豬已經回來啦 OK」也要先關,不然點小屋分頁沒反應(12-19 01:03 兩次巡場失敗)
        if p is not None and p[0] in ("x", "ok", "update", "data"):
            C.dismiss(img)
            time.sleep(1)
            continue
        if not C.pen_tab(img):
            if closed < 4 and close_left_open(img):
                closed, tries = closed + 1, tries + 1
                continue
            C.tap(335, 205)
            moved = True
            time.sleep(2.5)
            continue
        if C.on_pen(img, None) and C.popup(img) is None:
            if R.in_ranch(img):
                if FEEDING_RANCH:
                    return True
                C.tap(*R.SIGN_TO_PEN)
                moved = True
                time.sleep(2.5)
                continue
            try:
                C.set_view(False)           # 卡車、飼料落點都以右頁為準
            except Exception as e:          # noqa: BLE001
                say(f"切回右頁失敗:{e}")
                return False
            if moved:
                time.sleep(2)
            return True
        if C.popup(img) is not None:
            C.dismiss(img)
            time.sleep(1)
            continue
        time.sleep(2)               # 可能只是動畫/出貨結果,等一下再看
    img = shot()
    if ad_wait and img is not None and not C.pen_tab(img):
        say(f"不在小屋分頁(可能是卡車廣告插頁),最多等 {ad_wait} 秒")
        t0 = time.time()
        while time.time() - t0 < ad_wait:
            time.sleep(5)
            img = shot()
            if img is not None and C.pen_tab(img):
                return to_pen(3, 0)
    if late and img is not None and C.popup(img) is not None:
        C.dismiss(img)
        time.sleep(1)
        return to_pen(2, ad_wait, False)
    ok = img is not None and C.on_pen(img, None) and C.popup(img) is None and (FEEDING_RANCH or not R.in_ranch(img))
    if not ok:
        keep_fail_shot()
    return ok


def user_here(img):
    """停在小屋等豬時畫面變成別頁、或開著要點才會出現的視窗(要給嗎、豬的資料)= 有人在用(2026-12-28;使用者會用這兩台出價)。
    自己會跳出來的不算:公告和通知視窗、廣告(遊戲不在最前面)、當掉後的標題畫面、小豬誕生。"""
    if img is None:
        return False
    if (p := C.popup(img)) is not None:
        return p[0] in ("no", "panel")
    if C.pen_tab(img):
        return False
    import breed, game_guard
    return game_guard.in_front() and not game_guard.on_title(img) and not breed.born(C, img)


def feed_in_ranch(pen, pigs):
    """放牧場裡的豬照同樣的餵食規則餵(同圖分不出的、站在畫面邊緣的跳過,下次再餵)。
    2026-12-22:會搶吃的(guarded)先餵;牠沒吃到、還餓著 → 這輪不放牠不該吃的飼料。"""
    global FEEDING_RANCH
    sated = set()
    for q in sorted(pigs, key=lambda q: (not guarded(q), not heavy(q))):
        food = pick_food(q) if q["can_eat"] and not q["shippable"] else None
        if not food or q.get("ambiguous") or not 60 <= q["x"] <= 840:
            continue
        thief = [g for g in snatchers(pigs, food) if g["no"] not in sated and g["no"] != q["no"]]
        if thief:
            say(f"餵食延後 {q['breed']['name']} no{q['no']}:{thief[0]['breed']['name']} no{thief[0]['no']} 還餓著會搶吃,先不放{food}")
            continue
        FEEDING_RANCH = True
        try:
            if feed(pen, q, food, [q["no"]]) == "ok":
                sated.add(q["no"])
            to_pen()
        except RuntimeError as e:
            ai(f"放牧場餵 {q['breed']['name']} no{q['no']}:{e}")
        finally:
            FEEDING_RANCH = False


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


class Pen:
    """記憶體:豬 sprite 物件位址 → 之後可以快速讀位置(不用每次掃整個 heap)。"""

    def __init__(self):
        self.p = M.ensure_root()

    @property
    def regs(self):
        """每次重問:一輪會跑十幾分鐘,遊戲中途多拿的記憶體不在開頭那份清單裡(2026-12-29 前會漏看,豬吃了也沒看到)。"""
        return M.heap_regions(self.p)

    def pigs(self):
        pigs, now, wood = M.state()
        return pigs, wood

    def sprite_addrs(self):
        out = []
        for a, x, y in C.mumu_poop.census(self.p, self.regs, area=(-5000, 5000, -5000, 5000)).get(M.A["pig"], []):
            tex = read(self.p, a + M.TEX_OFF, 16).split(b"\0")[0].decode(errors="ignore")
            out.append((a, tex))
        return out

    def pos(self, addr):
        x, y = struct.unpack("<ff", read(self.p, addr + 0x50, 8))
        return round(M.S * x + M.PEN_DX), round(1600 - M.S * y + M.PEN_DY)

    def mates(self, addr):
        """和 addr 在同一個圖層的豬(含牠自己)[(位址, 貼圖)]:直接讀圖層的子物件清單,0.1 秒(掃整個記憶體 0.7 秒)。
        addr 不在清單裡了(小屋重新載入過)、讀不到 → []。"""
        try:
            mp = C.mumu_poop
            layer = struct.unpack("<Q", read(self.p, addr + mp.PARENT_OFF, 8))[0] & mp._PTR
            hits = [(a, name) for a, vt, _, name in game_layout.look(self.p, game_layout.kids(self.p, layer)) if vt == M.A["pig"]]
        except (OSError, TypeError, struct.error):
            return []
        return hits if any(a == addr for a, _ in hits) else []

    def addr_of(self, tex, near=None, addr=None):
        """貼圖 pig{tex} 的 sprite 位址;M.state() 給的 addr 還在就直接用,否則同貼圖取最靠近 near=(x,y) 的。"""
        if any(a == addr and t.startswith(f"pig{tex:03d}_") for a, t in self.mates(addr)):
            return addr
        hits = [a for a, t in self.sprite_addrs() if t.startswith(f"pig{tex:03d}_")]     # 貼圖名有補零:pig047_
        if addr in hits:
            return addr
        if len(hits) <= 1 or near is None:
            return hits[0] if hits else None
        return min(hits, key=lambda a: (self.pos(a)[0] - near[0]) ** 2 + (self.pos(a)[1] - near[1]) ** 2)

    def meals(self, nos):
        rs = M.rows(self.p, self.regs)
        return sum(len((rs[n].get("food") or "").split()) for n in nos if n in rs)

    def meals_all(self):
        """{no: 吃過幾次}(整欄)。用來判斷飼料到底被哪頭吃掉(2026-12-10:常被旁邊的豬搶吃)。"""
        return {n: len((r.get("food") or "").split()) for n, r in M.rows(self.p, self.regs).items()
                if r.get("isAlive") in ("1", None)}

    def row(self, no):
        return M.rows(self.p, self.regs).get(no)

    def asleep(self, addr):
        """這頭現在頭上有 Zzz(在睡)→ True。2026-12-15:睡著的豬不吃,飼料丟過去會被壓在身下拖不動。"""
        return bool(addr) and M.asleep(self.p, addr)


def note_codex_pending(pno):
    """出貨成功 → 記下 pNo,之後 codex_sync.py 會去圖鑑清 NEW、裁圖。
    2026-12-15(使用者指定):賺錢號也做,記在 codex_pending_money.json。"""
    try:
        import event_pigs
        if event_pigs.is_event(pno):          # 2026-12-22:活動豬不在圖鑑 1-6 卷,不用裁圖
            import event_new
            event_new.shipped(pno, "blue" if IS_BLUE else "money")     # 新活動豬:日報去 Event 圖鑑裁圖、登上網站
            return
    except Exception:                         # noqa: BLE001
        pass
    path = os.path.join(HERE, "codex_pending.json" if IS_BLUE else "codex_pending_money.json")
    try:
        cur = json.load(open(path, encoding="utf-8-sig"))
    except (OSError, ValueError):
        cur = []
    if pno not in cur:
        json.dump(cur + [pno], open(path, "w", encoding="utf-8"))


def layout_ok(pen):
    """遊戲更新後,記憶體裡物件的類別位址會變 → 重新找(game_layout.py)。平常(沒更新)什麼都不做。
    重找後還是讀不到豬、或豬的資料對不上 → 需要AI、False(這輪不動豬,免得餵錯、出錯貨)。"""
    found = game_layout.ensure(pen.p)
    if not found:
        return True
    say(found[1])
    for _ in range(3):
        pigs = pen.pigs()[0]
        if pigs and all("no" in q for q in pigs):
            return True
        time.sleep(2)
    import pen_label
    img = C.screen()
    lab = pen_label.label(img) if img is not None else None
    if not pigs and lab and lab[0] <= 2:   # 小屋真的沒有豬(剩的都在放牧場)→ 下一輪再找
        return True
    ai(f"遊戲更新後讀不到小屋的豬(讀到 {len(pigs)} 頭、有資料的 {sum('no' in q for q in pigs)} 頭,畫面上 {lab[0] if lab else '?'} 頭)"
       "→ 新版的資料格式可能變了,看 game_layout.py;這輪沒餵、沒出貨")
    return False


def learn_new(pigs):
    """小屋裡有養法還是猜的新活動豬 → 從遊戲自己的資料表讀(2026-12-29)。讀到了 → True,重讀一次小屋就會用新的養法。"""
    try:
        import event_new
        import pig_table
        nos = sorted({q["bType"] for q in pigs if q.get("bType") and not q.get("shippable") and event_new.guess(q["bType"])})
        got = event_new.learn(nos) if nos else []
        for b in got:
            say(f"新豬資料:#{b['pNo']} = {b['name']},{pig_table.text(b)}(遊戲自己的資料表)")
        return bool(got)
    except Exception as e:                    # noqa: BLE001  讀不到就照預設值養
        say(f"新豬資料讀取失敗:{str(e)[:80]}")
        return False


def new_event_pig(q):
    """2026-12-23(使用者要求):攻略資料沒有的新活動豬 → 每個編號每帳號叫醒 AI 查一次(之後由日報每天查)。"""
    try:
        import event_new
        if event_new.seen(q["bType"], "blue" if IS_BLUE else "money", q.get("nType")):
            ai(f"{event_new.WHY}{q['bType']} no{q['no']}:攻略資料和遊戲的資料表都查不到養法,上 pigfarmmix.net 查(已先用預設值養)")
    except Exception as e:                    # noqa: BLE001  登記失敗不影響巡場
        say(f"新活動豬登記失敗:{str(e)[:80]}")


def truck_here(img):
    if img is None:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(img[300:560, 500:900], TPL_TRUCK, cv2.TM_CCOEFF_NORMED))[1] >= 0.75


def wait_truck(max_s=90):
    """2026-12-09:出貨後卡車開走(「卡車回來之前放一下廣告」),連續出第二頭會拖了沒反應/按了出貨豬還在。
    等卡車回到畫面上;最多 max_s 秒。回傳 True = 卡車在。"""
    t0 = time.time()
    while True:
        img = shot()
        if truck_here(img):
            return True
        if time.time() - t0 > max_s:
            return False
        if img is not None and C.popup(img) is not None:
            C.dismiss(img)
        time.sleep(6)


def retry_count(no, reset=False):
    """同一頭出貨失敗的連續次數(跨巡場記在 ship_retry_*.json)。"""
    try:
        d = json.load(open(RETRY, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    k = str(no)
    if reset:
        d.pop(k, None)
    else:
        d[k] = d.get(k, 0) + 1
    json.dump(d, open(RETRY, "w", encoding="utf-8"))
    return d.get(k, 0)


def pt_now():
    """目前點數;讀不到 → None(收入只是紀錄,不能讓出貨停下來)。"""
    try:
        import pt_ocr
        return pt_ocr.read_pt(shot())
    except Exception:                       # noqa: BLE001
        return None


def ship_failed(name, pig, why):
    n = retry_count(pig.get("no", "?"))
    if n >= RETRY_AI:
        ai(f"出貨 {name} no{pig.get('no', '?')}:{why}(連續 {n} 次巡場)")
    else:
        say(f"出貨延後 {name} no{pig.get('no', '?')}:{why}(第 {n} 次,下次自動巡場再試)")
    return False


GRAB_DY = 30                            # 豬 sprite 位置約在頭部,往下 30px 按在身體中間
FOLLOW_MIN = 12                         # 按住小移後,豬位置要動這麼多 px 才算抓到
FOLLOW_NEAR = 20                        # 而且要跟在手指旁邊:三百多筆紀錄裡,真的抓到時 9 成在 10px 內(2026-12-30)
TRUCK_Y = 540                           # 出貨視窗開著時,車上那頭固定在 (667, 421);小屋裡的豬 y 都在 640 以上(2026-12-30 實測)
PARK_X = 800                            # 左頁的豬先拖到左頁畫面這個 x(= 右頁座標 350),再切右頁拖到卡車


GRAB_CANDS = [(0, 30), (35, 25), (-35, 25), (0, 0), (0, 55), (60, 30)]     # (dx, dy) 相對豬 sprite 位置的抓取偏移
CLEAR_OK = 90                           # 抓取點離別頭豬身體中心這麼遠(px)才算沒疊到


def pick_grab(pen, addr, x, y, shift, others, rank):
    """2026-12-17:左頁豬常貼畫面左緣、又和別頭疊在一起,固定抓 (0,+30) 會按到上層那頭或空地,6 次重試還抓同一點。
    改成:候選偏移依「離別頭豬多遠」排序,第 rank 次嘗試用第 rank 好的;畫面外的候選不用,太靠左緣的不往左偏。
    2026-12-30:有沒疊到別頭的點,重試也只在那些點裡輪流(以前越試越往疊到的點按,豬都走開了還會按到旁邊那頭)。"""
    pts = []
    for a in others or ():
        if a == addr:
            continue
        try:
            pts.append(pen.pos(a))
        except Exception:                 # noqa: BLE001
            pass
    scored = []
    for i, (dx, dy) in enumerate(GRAB_CANDS):
        sx = x + dx + shift
        if not 25 <= sx <= 875 or (sx < 110 and dx < 0):
            continue
        clear = min([((x + dx - ox) ** 2 + (y + dy - (oy + 30)) ** 2) ** 0.5 for ox, oy in pts] or [999])
        scored.append((-min(clear, 120), i, dx, dy, clear))
    if not scored:
        return 0, GRAB_DY
    if rank == 0 and scored and next((s for s in scored if s[1] == 0), (0, 0, 0, 0, 0))[4] >= CLEAR_OK:
        return 0, GRAB_DY                 # 預設點沒疊到別頭,第一次照舊
    scored.sort()
    good = [s for s in scored if s[4] >= CLEAR_OK] or scored
    s = good[rank % len(good)]
    return s[2], s[3]


def held_drag(pen, addr, dst, left, steps=8, others=None, rank=0):
    """2026-12-15:按住豬拖到 dst(螢幕座標)。按下前一刻才讀位置(豬一直在走,舊做法讀完位置 1~2 秒後才按,
    常按到空地 → 整個小屋被拖去捲動,出貨失敗)。按下後先小移一段,小屋圖層若跟著捲 = 沒按到豬 → 放開、回報 miss。
    2026-12-30:光看「豬動了」不夠,牠自己也會走(02:22 手指按著旁邊那頭,牠剛好往反方向走 24px → 賣錯豬)→ 還要跟在手指旁邊才算。
    回傳 "ok" / "miss"(沒按到,可以馬上重試) / "noview"(切不到那一頁)。"""
    def touch(act, px, py):
        C.adb("shell", "input", "motionevent", act, str(int(px)), str(int(py)))

    p = pen.p
    layer = struct.unpack("<Q", read(p, addr + C.mumu_poop.PARENT_OFF, 8))[0] & C.mumu_poop._PTR
    shift = C.set_view(left, layer)
    x, y = pen.pos(addr)                  # 最新位置(右頁座標)
    gdx, gdy = pick_grab(pen, addr, x, y, shift, others, rank)
    sx, sy = x + gdx + shift, y + gdy
    if not 20 <= sx <= 880:
        return "noview"
    base = C.shift_now(p, layer)
    touch("DOWN", sx, sy)
    time.sleep(0.25)
    # 2026-12-17:以前只在小移後讀一次位置,豬 sprite 的位置更新有延遲時,抓對了也被當 miss(12:18 no139 在空地也 miss)。
    # 改成邊慢慢往目標移、邊最多讀 6 次;豬動了 ≥FOLLOW_MIN 才算抓到,小屋圖層在捲就立刻放開。
    followed, scrolled, nx, ny, off, path = False, False, x, y, 999, [(sx - shift, sy)]
    for j in range(1, 7):
        f = 0.03 * j
        path.append((sx + (dst[0] - sx) * f - shift, sy + (dst[1] - sy) * f))
        touch("MOVE", path[-1][0] + shift, path[-1][1])
        time.sleep(0.12)
        if abs(C.shift_now(p, layer) - base) > 6:
            scrolled = True
            break
        try:
            nx, ny = pen.pos(addr)
        except Exception:                 # noqa: BLE001
            pass
        off = min(((nx - a) ** 2 + (ny - b) ** 2) ** 0.5 for a, b in path)      # 位置更新會慢一點 → 跟手指走過的每一點比
        if abs(nx - x) + abs(ny - y) >= FOLLOW_MIN and off <= FOLLOW_NEAR:
            followed = True
            break
    try:                                  # 診斷:之後能看出 miss 是捲動、沒跟著、還是睡著
        os.makedirs(os.path.join(HERE, "debug"), exist_ok=True)
        with open(os.path.join(HERE, "debug", "grab_log.txt"), "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%m-%d %H:%M:%S')} {'左' if left else '右'}頁 rank{rank} 豬({x},{y}) "
                     f"抓({gdx:+d},{gdy:+d}) 移動({nx - x:+d},{ny - y:+d}) 離手指{off:.0f} followed={followed} scrolled={scrolled} "
                     f"asleep={pen.asleep(addr)}\n")
    except Exception:                     # noqa: BLE001
        pass
    if scrolled or not followed:
        touch("UP", sx, sy)             # 小屋在捲 / 豬沒跟著手指 = 按到空地或別頭 → 放開重來
        time.sleep(0.8)
        return "miss"
    for i in range(1, steps + 1):
        touch("MOVE", sx + (dst[0] - sx) * i / steps, sy + (dst[1] - sy) * i / steps)
        time.sleep(0.08)
    time.sleep(0.3)
    touch("UP", *dst)
    if abs(C.shift_now(p, layer) - base) > 6:
        return "scroll"                   # 放開後畫面換頁:拖到右緣附近時小屋會自己捲回右頁,豬其實已放下,由呼叫端看豬的位置判斷
    return "ok"


def drag_to_truck(pen, addr, others, rank):
    """把這頭拖到卡車上放開;沒抓到 → raise RuntimeError。拖上車前的畫面留在 pen.before(查原因、比對病豬的視窗用)。ship() 和 plaza.move() 共用。
    2026-12-15:左頁的豬先在左頁拖到 PARK_X(右頁也看得到的位置)放下,再切右頁拖上卡車;拖到邊緣讓畫面自己捲的舊做法判斷時機不穩。"""
    pen.before = None
    if pen.pos(addr)[0] < C.EDGE:
        r = held_drag(pen, addr, (PARK_X, max(700, min(1150, pen.pos(addr)[1]))), True, others=others, rank=rank)
        time.sleep(1)
        # 2026-12-17:14:48 no? 左頁 followed=True 豬也確實到了 350,卻因為放開後畫面自己捲回右頁被判 miss
        # → 只要豬真的過了左緣就算成功,不再看放開後有沒有捲動
        if r not in ("ok", "scroll") or pen.pos(addr)[0] < C.EDGE:
            raise RuntimeError(f"左頁的豬移不到右邊({r})")
    C.set_view(False)
    pen.before = C.screen()
    r = held_drag(pen, addr, TRUCK, False, others=others, rank=rank)
    if r != "ok":
        raise RuntimeError(f"沒抓到豬({r})")


def on_truck(pen, addr):
    """「要去哪裡呢?」開著時,車上的就是這頭 → True。按 出貨 / 豬豬廣場 之前一定要看(2026-12-30:賣譚沃思豬,上車的是旁邊的愛麗榭/科雷薩)。"""
    try:
        return pen.pos(addr)[1] < TRUCK_Y
    except Exception:                     # noqa: BLE001
        return False


def locate(pen, pig):
    """拖上卡車前用編號重新認一次這頭 → (這頭現在的資料, 別頭的 sprite 位址);已經不在小屋 → None,呼叫端不可以再拖。
    2026-12-23:12-20 11:08 no204 在出貨途中離開小屋,舊程式找不到 sprite 就從牠【原本的位置】盲拖 3 次到卡車,
    那裡剛好站著別頭成豬的話會賣錯豬。記憶體偶爾會少讀 → 沒看到要連續 3 次才算不在。
    原本分得出是哪頭、現在卻和同圖的別頭分不出來(豬走了但資料列還在)→ 也當作沒看到。"""
    for k in range(3):
        if k:
            time.sleep(4)
        pigs = pen.pigs()[0]
        for q in pigs:
            if (q["tex"] == pig["tex"] and q.get("no") == pig.get("no") and q.get("place") in ("0", None)
                    and (pig.get("ambiguous") or not q.get("ambiguous"))):
                return q, [o["addr"] for o in pigs if o is not q]
        # 2026-12-23 05:40 賺錢號 no215:剛長成時只讀到小豬那份舊資料,編號對不上,明明在小屋卻被當成離開。
        # → 小屋的資料裡這個品種只有牠、畫面上這種成豬也只有一頭,那就是牠。
        same = [q for q in pigs if q["tex"] == pig["tex"]]
        if len(same) == 1 and pig["tex"] == pig.get("bType"):
            kin = [n for n, r in M.rows(pen.p, pen.regs).items() if r["bType"] == str(pig["tex"])
                   and r.get("isAlive") in ("1", None) and r.get("place") in ("0", None)]
            if kin == [pig.get("no")]:
                return same[0], [o["addr"] for o in pigs if o is not same[0]]
    return None


def ship(pen, pig):
    name = (pig.get("breed") or {}).get("name") or f"pNo{pig['bType']}"
    if not DRY and not wait_truck():
        return ship_failed(name, pig, "等 90 秒卡車還沒回來")
    pt0 = None if DRY else pt_now()
    for attempt in range(6):
        if attempt == 3:                  # 2026-12-10:前 3 次沒反應(豬可能在睡/動畫中)→ 回小屋等 45 秒再試 3 次
            to_pen()
            time.sleep(45)
        if DRY:
            say(f"[dry] 出貨 {name} no{pig.get('no', '?')} 從 ({pig['x']},{pig['y']}) 拖到卡車")
            return True
        found = locate(pen, pig)          # 2026-12-23:每次拖之前都確認這頭還在,不在就停,不從舊位置盲拖
        if found is None:
            return ship_failed(name, pig, "小屋裡認不到這頭了(可能已離開),沒有拖")
        me, others = found                # others:抓取點避開別頭豬用
        addr, x, y = me["addr"], me["x"], me["y"]
        n_before = sum(1 for _, t in pen.sprite_addrs() if t.startswith(f"pig{pig['tex']:03d}_"))
        grabbed = False                  # grabbed:拖曳有回報抓到豬,沒抓到的一律不算出貨視窗
        try:
            drag_to_truck(pen, addr, others, attempt)
            grabbed = True
        except Exception as e:            # noqa: BLE001
            say(f"拖曳出錯:{e}")
        ref = pen.before if pen.before is not None else C.screen()
        time.sleep(2)
        img = shot()
        btn = ship_dialog(img) if grabbed else None
        if btn and not on_truck(pen, addr):
            say(f"上車的不是 {name} no{pig.get('no', '?')} → 不賣,按 X 放回去再抓")
            btn = None
        # 病豬的出貨視窗沒有截圖可比對 → 樣板沒中時照舊看畫面變化,免得病豬出不掉傳染
        elif btn is None and grabbed and pig.get("sick") and box_changed(ref, img):
            btn = SHIP_BTN
        if btn:
            break
        try:                              # 2026-12-10:失敗的拖曳前後都存起來,之後才查得出原因
            zz = "_zzz" if pen.asleep(addr) else ""      # 2026-12-15:記下失敗時豬在不在睡,之後查睡著能不能拖
            tag = f"{time.strftime('%m%d_%H%M%S')}_no{pig.get('no', '?')}_{attempt}{zz}"
            os.makedirs(os.path.join(HERE, "debug", "shipfail"), exist_ok=True)
            C.imwrite(os.path.join(HERE, "debug", "shipfail", f"{tag}_before_{x}_{y}.png"), ref)
            C.imwrite(os.path.join(HERE, "debug", "shipfail", f"{tag}_after.png"), img)
        except Exception:
            pass
        if ship_dialog(img):              # 沒抓到、或上車的是別頭 → 按右上 X,to_pen 認不得這個視窗
            C.tap(*DIALOG_X)
            time.sleep(1)
        to_pen()                          # 跳出別的視窗(豬面板、小豬不能出貨)就關掉,再重抓重拖
        time.sleep(1.5)
    else:
        return ship_failed(name, pig, "拖了 6 次都沒出現出貨對話框(截圖 debug\\shipfail)")
    # 出貨動畫約 10 秒:每步「最短等待 → 之後每 0.6 秒比對畫面,連續 2 次幾乎不動就繼續」,最長仍是舊的固定秒數
    for i, (xy, min_w, max_w) in enumerate(((btn, 7, 12),(SHIP_CLOSE, 2, 5), (SHIP_OK, 2, 4))):
        C.tap(*xy)
        settle(min_w, max_w, f"ship{i}")
    img = shot()
    if img is not None and C.pen_tab(img) and not C.on_pen(img, None):
        C.tap(*RATE_X)                   # 評價視窗 / 其他結果視窗:點右上 X
        time.sleep(1.5)

    def is_gone():
        if sum(1 for _, t in pen.sprite_addrs() if t.startswith(f"pig{pig['tex']:03d}_")) < n_before:
            return True
        if "no" in pig:                   # 資料列消失或不再 isAlive 也算出貨了
            r = pen.row(pig["no"])
            return r is None or r.get("isAlive") not in ("1", None)
        return False

    gone = False
    for k in range(18):                   # 結果視窗開著時記憶體還沒移掉豬 → 回小屋後再等(最多約 90 秒)
        gone = is_gone()
        if gone:
            break
        if k in (1, 5) and not DRY:
            to_pen()
        time.sleep(3)
    if gone:
        gain = ""
        if pt0 is not None and to_pen():
            pt1 = pt_now()
            if pt1 is not None and 0 < pt1 - pt0 <= 100000:
                gain = f" +{pt1 - pt0}pt"
                global LAST_GAIN
                LAST_GAIN = pt1 - pt0
        say(f"出貨 {name} no{pig.get('no', '?')} ({pig.get('sex', '?')}){gain}")
        try:
            weekly_goal.shipped(ACCOUNT, pig)     # 夠重的記下來(任務頁一天只讀兩次)
        except Exception as e:                # noqa: BLE001
            say(f"週任務紀錄沒寫成({str(e)[:60]})")
        retry_count(pig.get("no", "?"), reset=True)
        note_codex_pending(SICK if pig.get("sick") else pig["bType"])     # 2026-12-15 起兩帳號都記
        return True
    to_pen()
    return ship_failed(name, pig, "按完出貨鈕,豬還在記憶體裡")


def _jload(name, default):
    try:
        with open(os.path.join(HERE, name), encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def keep_routes(btype):
    """這個品種(pNo)當親代、能配出【圖鑑還沒收集】的豬的所有路線 → [{"goal","steps"}];空 = 不留。
    2026-12-14 起配方來源 = docs\\pig-farm-mix-pig-list.md 的「配種配方」全表(breed_routes.py,最多 3 步);
    已收集看 codex_blue.json 的 collected。用 pNo 比對:武士豬 pNo51 / pNo161 不會搞混。"""
    if btype is None:
        return []
    try:
        import breed_routes as B
        return B.routes_for(int(btype), B.collected())
    except Exception as e:                      # 讀不到配方 → 不留,照常出貨
        ai(f"讀配種配方失敗:{e}")
        return []


NOTIFY_ROUTES = 6                               # 通知最多列幾條路線(短的在前)


def notify_plaza(name, no, routes, ps, sex="♀"):
    """放進廣場後傳通知到手機,列出這隻能走的配種路線(背景送出,不拖慢巡場)。"""
    lis = ""
    for r in routes[:NOTIFY_ROUTES]:
        lis += (f"<li><b>{r['goal']}</b><br>"
                + "<br>".join(f"{i}. {s}" for i, s in enumerate(r["steps"], 1)) + "</li>")
    if len(routes) > NOTIFY_ROUTES:
        lis += f"<li>…另有 {len(routes) - NOTIFY_ROUTES} 條(較長),目標:{'、'.join(dict.fromkeys(r['goal'] for r in routes[NOTIFY_ROUTES:]))}</li>"
    html = (f"<b>🐷 放進廣場</b><br>{name} no{no} {sex}(廣場 {ps['count']}/{ps.get('cap') or _jload('breed_keep.json', {}).get('plaza_cap', 4)})<br><br>"
            f"<b>🧬 配種路線</b><ul>{lis}</ul>"
            f"<i>時間 {time.strftime('%H:%M')}・routine.py</i>")
    try:
        import notify
        notify.send(f"🐷 BLUE|{name} no{no} {sex} 放進廣場", html)
    except Exception as e:                      # 通知失敗不影響巡場
        ai(f"放進廣場的通知沒送出:{e}")


PLAZA_STATE = "plaza_state.json" if IS_BLUE else "plaza_state_money.json"      # plaza.py 用同一個檔


def _save_plaza(ps):
    with open(os.path.join(HERE, PLAZA_STATE), "w", encoding="utf-8") as f:
        json.dump(ps, f, ensure_ascii=False, indent=1)


def money_keep(name, q):
    """2026-12-22(使用者同意):賺錢號長成的 ♀ 也放進廣場給使用者配種(升 4 級要配種 25 次)。
    設定在 breed_keep.json 的 money:max_plaza = 廣場最多幾頭(使用者自己放的也算),breed_until = 配種滿幾次就停。
    2026-12-29:滿了之後,週任務「配種出 N 隻」還差的時候照樣放(codex_breed.money_left)。
    配種次數看 account_snapshot.json(日報每天讀一次);頭數現場讀廣場分頁,讀不到或已滿 → 照舊出貨。
    回傳留種說明,None = 出貨。"""
    if q.get("sick") or (q.get("breed") or {}).get("event"):      # 病豬、活動豬不能配種 → 直接出貨(活動圖鑑也是出貨才登錄,2026-12-29)
        return None
    import codex_breed
    cap, left = int((_jload("breed_keep.json", {}).get("money") or {}).get("max_plaza", 0)), codex_breed.money_left()
    if left <= 0 or cap <= 0:
        return None
    import plaza
    r = plaza.peek_count()
    if not to_pen() or not r:
        say(f"{name} no{q['no']} ♀ 讀不到廣場頭數 → 照常出貨")
        return None
    if r[0] >= min(cap, r[1]):
        say(f"{name} no{q['no']} ♀ 廣場已有 {r[0]} 頭(賺錢號最多留 {cap} 頭)→ 出貨")
        return None
    if r[0] - weekly_goal.pregnant(ACCOUNT) >= left:
        say(f"{name} no{q['no']} ♀ 還要配 {left} 次,廣場已有 {r[0]} 頭,夠了 → 出貨")
        return None
    return f"等自動配種(還要配 {left} 次)"


def mission_keep(name, q):
    """BLUE:週任務「配種出 N 隻」還差 → 配不出新圖鑑的一般 ♀ 也放進廣場,codex_breed.py 借最便宜的公豬配(2026-12-29)。
    廣場照 breed.FREE 留空格給要配新圖鑑的。回傳說明,None = 出貨。"""
    try:
        if q.get("sick") or not 1 <= int(q.get("bType") or 0) < 800 or weekly_goal.sows(ACCOUNT) <= 0:
            return None
        import breed, plaza
        r = plaza.peek_count()
        return "週任務還要配種,借公豬配" if to_pen() and r and r[0] + 1 <= r[1] - breed.FREE else None
    except Exception as e:                      # noqa: BLE001  判斷失敗 → 照常出貨
        say(f"{name} no{q['no']} ♀ 週任務配種判斷失敗({str(e)[:60]})→ 照常出貨")
        return None


def male_keep(name, q):
    """2026-12-22(使用者要求):BLUE 精英豬收集到之後,留一頭公的精英豬給使用者配純種豬(租不到,只能自己留)。
    2026-12-23:廣場有中國品種的 ♀ 在等 → 另一種中國品種的 ♂ 也留,codex_breed.py 配中國雜種豬。
    公的雜種豬平常由 breed.py 自動配;breed.py 關掉時才走這裡,留一頭給使用者配 精英豬 / 婚禮豬(任何顏色都可以)。
    廣場裡已有同樣用途的公豬就不留。回傳 (說明, 路線) 或 (None, [])。"""
    try:
        import breed_routes as B, plaza
        got = B.collected()
        if not B.male_goals(q.get("bType"), got):
            return None, []
        rows = plaza.pigs_in()
        if not to_pen() or rows is None:
            say(f"{name} no{q['no']} ♂ 讀不到廣場有哪些豬 → 照常出貨")
            return None, []
        return B.male_pair(int(q["bType"]), got, rows)
    except Exception as e:                      # noqa: BLE001  判斷失敗 → 照常出貨
        say(f"{name} no{q['no']} ♂ 留種判斷失敗({str(e)[:60]})→ 照常出貨")
        to_pen()
        return None, []


def aging(q):
    """正在養的老豬候選(old_pig.py;賺錢號只有集章活動指定老豬時才養)→ 預計變老的時間;不是 → None。讀狀態出錯 → None(照常出貨)。"""
    try:
        return old_pig.keeping(q)
    except Exception as e:                      # noqa: BLE001
        say(f"養老豬狀態讀不到({str(e)[:60]})→ 照常出貨")
        return None


def ship_last(pen, q):
    """不留種、真的要賣了:先看要不要留下來養成老豬(BLUE,或集章活動要的;一次一頭),不用才出貨。"""
    end = STAMP["end"] if old_pig.PNO in stamps() else None
    if (IS_BLUE or end) and not DRY:
        try:
            why = old_pig.take(q, got=None if IS_BLUE else collected_money(), end=end, usual=IS_BLUE)
        except Exception as e:                  # noqa: BLE001
            why = None
            say(f"養老豬判斷失敗({str(e)[:60]})→ 照常出貨")
        if why:
            say(f"養老豬 {q['breed']['name']} no{q['no']}:{why}")
            return False
    return ship_old(pen, q)


def ship_old(pen, q):
    """出貨;是老豬 → 記下養成了。"""
    ok = ship(pen, q)
    if ok and not DRY and q.get("bType") == old_pig.PNO:
        old_pig.shipped(q)
    return ok


def collected_money():
    import hunt_plan
    return hunt_plan.collected("money")[0]


def ship_or_keep(pen, q):
    """2026-12-14(使用者指定):以下全部符合才放進豬豬廣場(配種由使用者做),否則出貨:
    1 只放 ♀  2 BLUE:是 pig-farm-mix-pig-list 配種配方的親代,且能配出圖鑑沒收集的豬(keep_routes);
      賺錢號(2026-12-22 起):配種次數還沒滿、廣場沒超過上限(money_keep)  3 廣場有空位
    2026-12-22 起 BLUE 另外:雜種豬(公母)、配不出新圖鑑的 ♀、一般 ♂ 由 breed.py 放進廣場自動配種,多生雜種豬(不發通知)。
      2026-12-29:雜種豬能直接配出新圖鑑的(廣場有自己的野豬在等 × 肉色;♀ 借一次公豬就有的)改由 codex_breed.py 配。
    4 BLUE 放進去後傳通知到手機並列出配種路線(賺錢號不發,寫在日報)  5 這隻放不進去未滿 3 次(3 次後改出貨)。
    2026-12-15:廣場頭數自動判定 —— 不再用記錄的 count 擋;直接試著放,plaza.move 回 3(廣場已滿)就改出貨,
    放進去後 plaza.py 讀廣場分頁「N/M 頭」寫進 PLAZA_STATE。使用者取走母豬不用再跑 --set-count。"""
    name = (q.get("breed") or {}).get("name")
    if aging(q):                                # 2026-12-23:養老豬中的那頭不賣、不進廣場
        return False
    if q.get("bType") in stamps():              # 2027-01-01:集章活動還差的指定豬 → 直接出貨,不放廣場、不養老豬
        say(f"集章活動要的:{name} no{q['no']} → 直接出貨")
        ok = ship_old(pen, q)
        if ok and not DRY:
            stamps().discard(q["bType"])
        return ok
    if (p := HEAVY.get(q["no"])) and (grow_weight.kg(q) or 0) >= p["need"]:
        say(f"週任務:{name} no{q['no']} {grow_weight.kg(q)}kg,夠重了 → 直接出貨")
        return ship(pen, q)
    routes, why, auto, on, mix = [], None, False, False, False
    if IS_BLUE and not DRY:
        try:
            import breed
            on, mix = breed.active(), breed.is_mix(q.get("bType") or 0)
        except Exception as e:                  # noqa: BLE001  自動配種壞了 → 照原本的規則
            say(f"自動配種判斷失敗({str(e)[:60]})→ 照原本的規則")
    if on and mix:                              # 雜種豬(公母)都交給 breed.py 互相配;能直接配出新圖鑑的先給 codex_breed.py(2026-12-29)
        try:
            import codex_breed
            why = codex_breed.direct(q.get("bType"), q.get("sex"))
        except Exception as e:                  # noqa: BLE001
            say(f"借公豬判斷失敗({str(e)[:60]})→ 照舊雜種互配")
    elif q.get("sex") == "♀" and not DRY:
        if IS_BLUE:
            routes = keep_routes(q.get("bType"))
            why = f"可配:{'、'.join(dict.fromkeys(r['goal'] for r in routes))}" if routes else None
        else:
            why = money_keep(name, q)
    elif q.get("sex") == "♂" and IS_BLUE and not DRY and not q.get("sick"):
        why, routes = male_keep(name, q)
    if on and not why:                          # 配對、收回由 hourly 收尾的 breed.py 做
        why = breed.want(q)
        auto = bool(why) and breed.room(sys.modules[__name__], q)
        why = why if auto else None
    mission = not why and IS_BLUE and q.get("sex") == "♀" and not mix and not DRY and mission_keep(name, q)
    why = why or mission or None
    sex = q.get("sex")
    if why:
        keep = _jload("breed_keep.json", {})
        ps = _jload(PLAZA_STATE, {"count": 0, "fail": {}})
        if ps.get("fail", {}).get(str(q["no"]), 0) < 3:
            import plaza
            r = plaza.move(pen, q)
            if r == 3:
                ps = _jload(PLAZA_STATE, {"count": 0, "fail": {}})      # plaza.py 可能剛寫入頭數
                if plaza.LAST:
                    ps["count"] = plaza.LAST["count"]
                else:                                   # 只看到「滿」字、沒讀到頭數 → 記成上限
                    ps["count"] = max(ps.get("count", 0), keep.get("plaza_cap", 4))
                ps.get("fail", {}).pop(str(q["no"]), None)
                _save_plaza(ps)
                say(f"{name} no{q['no']} {sex} 可留種,但廣場已滿({ps['count']}/{plaza.LAST.get('cap', keep.get('plaza_cap', 4))})→ 出貨")
                return ship_last(pen, q)
            ps = _jload(PLAZA_STATE, {"count": 0, "fail": {}})          # 重讀:plaza.py 已寫入最新頭數
            if r == 0:
                if not plaza.LAST:                      # 讀不到廣場頭數 → 照舊 +1
                    ps["count"] = ps.get("count", 0) + 1
                ps.setdefault("log", []).append(f"{time.strftime('%Y-%m-%d %H:%M')} {name}{'♂' if sex == '♂' else ''} no{q['no']}")
                _save_plaza(ps)
                say(f"留種:{name} no{q['no']} {sex} 放進豬豬廣場({ps['count']}/{plaza.LAST.get('cap', keep.get('plaza_cap', 4))}),{why}")
                if auto:
                    breed.added(q)
                elif IS_BLUE and not mission:
                    import codex_breed              # 2026-12-23:腳本會借公豬配的,不用叫使用者配
                    if not codex_breed.auto_ok(q.get("bType"), sex):
                        notify_plaza(name, q["no"], routes, ps, sex)
                return True
            ps.setdefault("fail", {})[str(q["no"])] = ps.get("fail", {}).get(str(q["no"]), 0) + 1
            if r == 2 and IS_BLUE:                  # 按了「豬豬廣場」但畫面回不來 → 可能其實放進去了,breed.adopt 到廣場時再確認(2026-12-27 牛仔豬 no319)
                ps.setdefault("unsure", {})[str(q["no"])] = dict(name=name, bType=int(q["bType"]), sex=sex, auto=auto,
                                                                rare=int((q.get("breed") or {}).get("rare") or 0), at=time.strftime("%Y-%m-%d %H:%M"))
            _save_plaza(ps)
            # 2026-12-15:第 1 次失敗多半下一輪重試就成功 → 只記延後;連續 PLAZA_AI 次才叫醒 AI。
            # 畫面真的壞掉的話,呼叫端的 to_pen() 會失敗、routine 回 2,一樣會叫醒。
            n = ps["fail"][str(q["no"])]
            how = f"(畫面不對,看 {SHOT})" if r == 2 else ""
            if n >= PLAZA_AI:
                ai(f"{name} no{q['no']} {sex} 放進廣場失敗{how}(連續第 {n} 次),下次巡場再試,3 次後改出貨")
            else:
                say(f"留種延後 {name} no{q['no']} {sex} 放進廣場失敗{how}(第 {n} 次,下次自動巡場再試,3 次後改出貨)")
            return False
        say(f"{name} no{q['no']} {sex} 可留種,但放進廣場失敗 3 次 → 出貨")
    return ship_last(pen, q)


# 2026-12-22:伊比利亞豬(橡子餵食)pNo7 只能吃橡子才養得成,但牠肚子餓時地上有什麼都吃 → BLUE 3 頭(no124/148/216)
# 共搶吃 12 次雜糧,全在離上一餐滿間距之後;最後都沒養成(no216 確定變成放牧餵食 pNo8)。別的挑食豬沒有搶吃的紀錄。
# → 牠一餓就最先餵橡子,吃滿 10 次之後也繼續餵(順便長體重,長成時還要 ≥160kg,見 grow_weight.py);牠醒著又餓時不放別的飼料。
GUARD = {7}
HUNGRY_WAIT = 180                         # 秒:餵完後最多再等這麼久,等快餓的豬(整輪合計);自動巡場用 --stay 等更久
FEED_TAIL = 360                           # 秒:--stay 等完之後最多再開始餵這麼久(自動巡場 = 這輪第 16 分鐘),還沒餵的留到下一輪;難餵的一頭要 4~6 分鐘,不設上限一天會有幾輪超過 hourly.py 的時限被中斷
LONG_NAP = 60                             # 秒:要等得比這久 → 先叫醒已經餓的豬,等完先確認還在小屋
GUARD_MARGIN = 3                         # 再幾分鐘就餓了 → 也先等牠餓、餵完牠再餵別頭


def guarded(q):
    return bool(q.get("breed")) and q.get("bType") in GUARD and not q["shippable"] and not q["sick"]


def heavy(q):
    """有體重目標、現在要吃比雜糧好的(精英豬等)→ 最先餵。2026-12-29:大家同時餓的時候牠會先搶別頭的雜糧,
    一次少長約 0.9 公斤,之後要多花約 1000pt 的飼料補回來。"""
    return weight_food(q) not in (None, "雜糧")


def snatchers(pigs, food):
    """現在放 food 會被誰搶去吃壞的:醒著、餓了(或快餓了)、而且 food 不是牠該吃的。"""
    return [g for g in pigs if guarded(g) and food not in g["breed"]["likes"] and not g.get("asleep")
            and (g["can_eat"] or g["eat_in_min"] < GUARD_MARGIN)]


NEAR = 160                                # px:醒著又餓的豬離飼料這麼近就可能吃掉
DEAR = 300                                # pt:這個價錢以上的飼料,別隻餓著的豬在旁邊就先不買
CLEAR_WAIT = 60                           # 秒:一輪最多為了等旁邊的豬走開多花這麼久


def would_eat(g, food):
    """g 現在看到地上的 food 會不會吃:醒著、餓了,而且是牠吃的(挑食的只吃喜歡的;GUARD 那種什麼都吃)。"""
    return not g.get("asleep") and g["can_eat"] and (g["breed"]["likes"] == ["不挑食"] or food in g["breed"]["likes"] or guarded(g))


def where(pen, q):
    """豬現在的位置(右頁座標);讀不到 → 上次掃描時的。"""
    try:
        return pen.pos(q["addr"])
    except Exception:                     # noqa: BLE001
        return q["x"], q["y"]


def rivals(pen, q, food, pigs):
    """現在餵 q 這份 food,會被旁邊誰吃錯:貴的被別隻吃掉,或要吃好料的(heavy)吃到這份便宜的。
    買了的飼料先落在畫面中間(牠那一頁),再拖到牠旁邊 → 兩個地方都看。"""
    x, y = where(pen, q)
    spots = (FOOD_DROP[0] - (C.PAGE_SHIFT if x < C.EDGE else 0), FOOD_DROP[1]), (x, y)
    out = []
    for g in pigs:
        if g["no"] != q["no"] and would_eat(g, food) and (PRICE[food] >= DEAR or heavy(g) or g["no"] in STARVE):
            gx, gy = where(pen, g)
            if min((gx - a) ** 2 + (gy - b) ** 2 for a, b in spots) < NEAR ** 2:
                out.append(g["no"])
    return out


def next_to_feed(pen, line, pigs):
    """line = 照原本順序排好的 [(…, no, q, food)] → 第一頭旁邊沒有誰會吃錯的;都有 → None(等牠們走開)。
    2026-12-29:兩份 800pt 的高級MIX 一落地就被旁邊餓著的豬吃掉;先餵旁邊那頭(免費雜糧),牠飽了就不會搶。"""
    if guarded(line[0][3]) or not STARVE and not any(PRICE[t[4]] >= DEAR or heavy(t[3]) for t in line):
        return line[0]
    return next((t for t in line if not rivals(pen, t[3], t[4], pigs)), None)


def soon_hungry(pigs, budget, held=()):
    """剩下的等待秒數(budget)內會餓的豬裡,最快那頭還要幾秒;沒有 → 0。在睡的也等(餓了可以切頁叫醒)。
    held:長成了但留著餵滿 10 次的,也等(早點餵滿、早點空出位置)。"""
    left = []
    for q in pigs:
        if (q["shippable"] and q["no"] not in held) or q["can_eat"] or q.get("minSinceEat") is None or not pick_food(q):
            continue
        s = (q["breed"]["interval_min"] - q["minSinceEat"]) * 60 + 5     # +5:minSinceEat 只到小數 1 位
        if s <= budget:
            left.append(max(5, round(s)))
    return min(left, default=0)


_WANT = {}
ELITE, PURE = 143, 163                    # 精英豬 × 精英豬 → 純種豬
RENT = 4000                               # pt:借一頭精英 ♂ 的租金(2026-12-25 借過)
BOAR = set()                              # 這輪要留著等精英 ♀ 的那頭精英 ♂(pick_boar)


def pick_boar(pigs):
    """精英 ♂ 只要一頭在廣場等精英 ♀(breed_routes.male_pair:已經有一頭就不再留)。廣場還沒有 → 小屋裡最重的那頭。
    其他精英 ♂ 養到 160kg 只多賣差價。2026-12-29:no350 快好了,又生了 no360 ♂,本來要再花約 16000pt。"""
    BOAR.clear()
    boys = [q for q in pigs if q.get("bType") == ELITE and q.get("sex") == "♂" and "no" in q]
    if not IS_BLUE or not boys:
        return
    try:
        import codex_watch
        here = codex_watch.plaza_herd()   # 上次到廣場時記的,自己的、還能配的
    except Exception:                     # noqa: BLE001  讀不到廣場 → 當作沒有
        here = []
    if (ELITE, "♂") not in here:
        BOAR.add(max(boys, key=lambda q: (bool(q["shippable"]), grow_weight.kg(q) or 0))["no"])


def weight_cap(pig):
    """為了體重最多花多少飼料錢:BLUE 還沒收集的不限(None);其他 = 養成比養失敗多賣的錢(基數差)。
    精英豬收集過之後還要配純種豬:♀ 不限(借不到);♂ 留一頭(pick_boar)= 差價 + 省下的租金,第二頭起 = 差價。"""
    pno = pig["bType"]
    if pno not in _WANT:
        try:
            import hunt_plan
            got = hunt_plan.collected("blue" if IS_BLUE else "money")[0]
        except Exception:                 # noqa: BLE001  讀不到圖鑑 → 當作收集過,不亂花錢
            got = {pno, PURE}
        bd, fail = M.breeds(), grow_weight.LIMIT[pno][2]
        _WANT[pno] = got, max(0, (bd.get(pno) or {}).get("price", 0) - (bd.get(fail) or {}).get("price", 0)) if fail else 0
    got, more = _WANT[pno]
    if IS_BLUE and pno not in got:
        return None
    if IS_BLUE and pno == ELITE and PURE not in got:
        return more + (RENT if pig.get("no") in BOAR else 0) if pig.get("sex") == "♂" else None
    return more


ACCOUNT = "blue" if IS_BLUE else "money"
STAMP = {}                                # 集章活動(event_stamps.py):want = 還差的指定豬 {pNo}(一輪讀一次,出貨了就劃掉)、end = 活動結束時間
STARVE = {}                               # {no: 要變成的雜種豬 pNo}:這幾頭不餵,長成就會變(2027-01-01)


def stamps():
    """集章活動還差的指定豬 {pNo};沒有集章、不知道名單、讀不到 → 空的。"""
    if "want" not in STAMP:
        STAMP.update(want=set(), end=None)
        try:
            import event_stamps
            e, _ = event_stamps.now_on(ACCOUNT)
            STAMP.update(want=set(event_stamps.missing(ACCOUNT)), end=e and e["end"])
        except Exception as e:            # noqa: BLE001  活動資料壞了不影響巡場
            say(f"集章活動讀不到({str(e)[:60]})→ 照平常養")
    return STAMP["want"]


def pick_starve(pigs, parents=()):
    """集章活動指定的雜種豬:挑同顏色的便宜小豬不餵,長成就會變成雜種豬(event_stamps.sources)。每次重讀小屋都重挑:搶到飼料、養成了的就換一頭。"""
    STARVE.clear()
    if not stamps():
        return
    try:
        import event_stamps
        STARVE.update(event_stamps.sources(ACCOUNT, [q for q in pigs if "no" in q and q.get("breed") and q["no"] not in parents], stamps()))
    except Exception as e:                # noqa: BLE001
        say(f"集章活動挑豬失敗({str(e)[:60]})→ 照平常餵")


HEAVY = {}                                # 週任務「出貨 N 隻 160kg 以上」這輪挑中的 {no: weekly_goal.kg_plan 的結果}(2026-12-29)


def pick_heavy(pigs, parents=()):
    """週任務要很重的豬:從小屋的豬裡挑還要花最少的幾頭,多餵到夠重。沒有這種任務 → 不挑。"""
    HEAVY.clear()
    try:
        HEAVY.update(weekly_goal.kg_picks(ACCOUNT, [q for q in pigs if "no" in q and q.get("breed")], eats, PRICE,
                                          lambda q: q["no"] not in parents and heavy_ok(q)))
    except Exception as e:                # noqa: BLE001  任務資料壞了不影響巡場
        say(f"週任務 160kg 判斷失敗({str(e)[:60]})→ 照平常養")


def heavy_ok(q):
    """這頭可以拿來養重:體重沒有別的條件、不用放牧、不是要留著配種或養老豬的。"""
    b = q["breed"]
    if q["no"] in STARVE or q.get("sick") or b.get("unknown") or b.get("eat_max") or (b.get("exer") and not q.get("exer_done")) or q.get("bType") in grow_weight.LIMIT \
            or grow_weight.failing(q) or aging(q):
        return False
    if not IS_BLUE:
        return True
    import breed
    return not breed.is_mix(q["bType"]) and not (keep_routes(q["bType"]) if q.get("sex") == "♀" else breed.B.male_goals(q["bType"], breed.B.collected()))


def heavy_plan(q):
    """挑中的豬現在的計畫(照最新體重重算);沒挑中、來不及了 → None。"""
    p = HEAVY.get(q.get("no"))
    return p and weekly_goal.kg_plan(q, p["need"], eats(q), PRICE, p["end"])


def eats(q):
    """這頭能吃的飼料。"""
    return [f for f in q["breed"]["likes"] if f in FOOD_X] or list(FOOD_X)


def weight_plan(pig):
    """長成時體重有下限、還沒到的豬 → grow_weight.plan 的結果;其他 → None(2026-12-23 門檻改正,見 grow_weight.py)。
    週任務要養重的(HEAVY)→ 還沒夠重時的計畫,長成後留著的也算。"""
    if pig.get("no") in HEAVY and pig.get("breed"):
        p = heavy_plan(pig)
        return p if p and p["kg"] < p["need"] else None
    if pig.get("bType") not in grow_weight.LIMIT or not pig.get("breed") or pig["shippable"] or grow_weight.failing(pig):
        return None
    b, now = pig["breed"], dt.datetime.now()
    foods = eats(pig)
    times = max(1, int((feed10.eta(b, now) - now).total_seconds() / 60 // feed10.cadence(b)) + 1)
    return grow_weight.plan(pig, foods, PRICE, times, weight_cap(pig))


def weight_food(pig):
    """為了體重現在該餵什麼;不需要、來不及、不划算 → None。"""
    return (weight_plan(pig) or {}).get("food")


def pick_food(pig):
    b = pig["breed"]
    if pig.get("no") in STARVE:
        return None
    likes = [f for f in b["likes"] if f in FOOD_X]
    if b.get("unknown"):                  # 沒資料的新活動豬:只餵免費雜糧,不花 pt
        return "雜糧" if len(pig.get("foods") or []) < b["need"] else None
    if b.get("eat_max") and len(pig.get("foods") or []) >= b["eat_max"]:
        return None                       # 「剛好 N 次」的豬,多餵會養成失敗
    if grow_weight.failing(pig):          # 2026-12-25:要養成社畜豬 / 新娘豬 → 免費雜糧餵滿最少次數就停
        return "雜糧" if b["fed_ok"] < b["need"] else None
    if grow_weight.full(pig):
        return None                       # 體重有上限的豬,吃滿最少次數就停
    if not likes:                         # 不挑食
        return weight_food(pig) or "雜糧"
    if b["fed_ok"] >= b["need"] and not guarded(pig):
        # 達標後:體重不夠的繼續餵;不然看多花的飼料錢划不划算、來不來得及湊滿 10 次(+1000pt,feed10.py)
        return weight_food(pig) or feed10.extra(pig, likes, PRICE)
    eaten = set(pig.get("foods") or [])
    todo = [f for f in likes if f not in eaten] or likes
    if pig.get("no") in HEAVY and todo is likes and (f := weight_food(pig)):
        return f                          # 每種都吃過了 → 剩下的次數照體重挑
    return min(todo, key=lambda f: PRICE[f])


def foods_on_ground(pen, pig_addr=None):
    """{位址: (右頁座標 x, y)};讀不到小屋圖層 → {}。給豬的位址就直接用牠的 parent 當圖層(少掃一次記憶體)。"""
    mp = C.mumu_poop
    layer = (struct.unpack("<Q", read(pen.p, pig_addr + mp.PARENT_OFF, 8))[0] & mp._PTR
             if pig_addr else mp.pen_layer(pen.p))
    out = {}
    if layer and not M.A["food"]:       # 遊戲更新後第一次餵:從圖層的子物件認出飼料是哪一類
        game_layout.learn_food(pen.p, layer)
    # 類別 A["food"]、貼圖 foodNN.png 且掛在小屋圖層上的 = 地上的飼料
    try:
        for a, vt, _, name in game_layout.look(pen.p, game_layout.kids(pen.p, layer)) if layer else ():
            if vt == M.A["food"] and name.startswith("food"):
                out[a] = pen.pos(a)
    except (OSError, struct.error):       # 小屋剛好重新載入 → 當作沒看到,呼叫端會再讀
        pass
    return out


GRABS = ((0, 0), (-35, 8), (35, 8), (0, -18), (-25, -12), (25, -12), (0, 15))   # 飼料堆上可以抓的點(相對中心)
BODY = (-75, 75, -60, 95)                # 豬 sprite 位置 → 身體範圍 x0,x1,y0,y1(2026-12-15 對截圖估的)
DROP_OX = (0, -40, 40, -70, 70)         # 飼料放在目標豬旁邊的橫向偏移候選(太遠牠不一定會走過去吃)
COVER_WAIT = 4                          # 飼料全被豬蓋住時,等醒著的豬走開的秒數
DROP_WAIT = 8                           # 秒:買了飼料等它出現在地上。這個和 EAT_WAIT 以前是靠「掃一次記憶體 4 秒」撐出來的,
EAT_WAIT = 25                           # 秒:飼料拖到豬旁邊後等牠走過去吃          2026-12-29 掃描變快(mumu_mem.read_many)後改成看時間


def still(pen, addr):
    """這個東西的位置,等它不動了才回傳(剛買的飼料會往下掉)。"""
    a = pen.pos(addr)
    for _ in range(10):
        time.sleep(0.3)
        b = pen.pos(addr)
        if b == a:
            break
        a = b
    return a


def covered(pt, bodies):
    """pt(右頁座標)有沒有在任何一頭豬的身體範圍裡。"""
    return any(BODY[0] < pt[0] - bx < BODY[1] and BODY[2] < pt[1] - by < BODY[3] for bx, by in bodies)


def wake_pen():
    """切到圖鑑再切回小屋(約 8 秒)→ 成功 True。2026-12-24 實測:小屋重新載入後,原本在睡的豬 6/6 都醒了,
    豬的位置重新分布(壓在飼料上的會離開),地上的飼料留在拖到的地方。之後 sprite、飼料、圖層的記憶體位址全部換新,要重讀。"""
    if FEEDING_RANCH:                     # 放牧場裡不切
        return False
    C.goto_tab("codex")
    return bool(to_pen())


def feed(pen, pig, food, group):
    """回傳 "ok"(目標/同圖那組吃到)、"stolen"(別頭吃掉了)、"none"(整欄都沒人吃,飼料多半還在地上)、"fail"、
    "asleep"(在睡,沒買飼料)。
    2026-12-10 修:以前只看目標那頭,被別頭搶吃也當沒吃、還繼續拖 4 次 → 改成看整欄誰的次數變多。"""
    name = pig["breed"]["name"]
    tag = f"{name} no{pig['no']} {food}"
    if DRY:
        say(f"[dry] 餵 {tag}({PRICE[food]}pt)")
        return "ok"
    before = pen.meals_all()
    addr = pen.addr_of(pig["tex"], (pig["x"], pig["y"]), pig.get("addr"))
    if pig.get("linked") and pen.asleep(addr):   # 2026-12-15:在睡 → 不買飼料(睡著不吃,飼料會被壓住)
        return "asleep"
    C.set_view((pen.pos(addr)[0] if addr else pig["x"]) < C.EDGE)   # 先切到豬那一頁再買飼料
    had = set(foods_on_ground(pen, addr))  #買之前地上已有的飼料,用來認出新買的那份
    yes = None
    for attempt in range(2):              # 沒出現確認框:多半是通知視窗(升級等)擋住 → 關掉再試一次
        C.adb("shell", "input", "tap", str(FOOD_X[food]), str(FOOD_Y))
        for _ in range(4):
            time.sleep(0.8)
            img = shot()
            yes = yes_btn(img)
            if yes:
                break
        if yes or attempt:
            break
        if img is not None and C.popup(img) is not None:
            C.dismiss(img)
        elif img is not None and C.pen_tab(img) and not C.on_pen(img, None):
            C.tap(*RATE_X)                # 評價視窗等:點右上 X
            time.sleep(1.5)
        to_pen()
    if not yes:
        ai(f"餵 {tag}:點飼料後沒出現確認對話框(畫面存 {os.path.basename(SHOT)})")
        return "fail"
    C.adb("shell", "input", "tap", *map(str, yes))
    time.sleep(1.5)
    addr = pen.addr_of(pig["tex"], (pig["x"], pig["y"]), pig.get("addr"))
    mine = spot = None                    # 新飼料的位址、上一次拖之前它的位置
    stuck = 0                             # 連續幾次拖了沒動(被豬蓋住)
    mp = C.mumu_poop
    layer = (struct.unpack("<Q", read(pen.p, addr + mp.PARENT_OFF, 8))[0] & mp._PTR) if addr else mp.pen_layer(pen.p)
    others = lambda: [a for a, _ in pen.mates(addr) or pen.sprite_addrs() if a != addr]
    other_addrs = others()
    wakes, weights = 0, {}
    bubbles = not bubble_log.done()       # 泡泡對照圖收齊了就不用讀體重(每次多掃一次記憶體)

    def ate(watch=None):
        """有豬吃到了 → "ok"(目標/同圖那組)或 "stolen"(別頭);還沒 → None。"""
        now = pen.meals_all()
        eaters = sorted(n for n, c in now.items() if c > before.get(n, 0))
        if not eaters:
            return None
        if watch and bubbles:
            row = pen.row(eaters[0])
            watch.save(eaters[0], food, weights.get(eaters[0]), row and row.get("weight"))
        cost = f"(-{PRICE[food]}pt)" if PRICE[food] else ""
        if any(n in group for n in eaters):   # 同圖的豬分不出是哪頭 → 那組有人吃到就算
            say(f"餵 {tag}{cost}")
            soft_retry.bump(f"feed:{pig['no']}", reset=True)
            return "ok"
        say(f"餵 {tag}{cost}:被 " + "、".join(f"no{n}" for n in eaters) + " 吃掉了")
        return "stolen"

    def rewake():
        """切頁叫醒/散開豬,重新認出這頭豬和地上的飼料;不能切、認不出來 → False。"""
        nonlocal addr, layer, other_addrs, mine, spot, had, wakes
        if FEEDING_RANCH or not pig.get("linked") or wakes >= WAKE_MAX:
            return False
        wakes += 1
        if not wake_pen():
            return False
        addr = next((q.get("addr") for q in pen.pigs()[0] if q.get("no") == pig["no"] and q.get("linked")), None)
        if not addr:
            return False
        layer = struct.unpack("<Q", read(pen.p, addr + mp.PARENT_OFF, 8))[0] & mp._PTR
        other_addrs = others()
        ground = foods_on_ground(pen, addr)
        near = [f for f, (fx, fy) in ground.items() if abs(fx - FOOD_DROP[0]) + abs(fy - FOOD_DROP[1]) < 60]
        mine = (near or list(ground) or [None])[0]     # 飼料會回到落點;疊在一起的分不出來,拖到哪份都一樣
        had, spot = set(ground) - {mine}, None
        return True

    for attempt in range(6 + WAKE_MAX):
        x, y = pen.pos(addr) if addr else (pig["x"], pig["y"])   # 每次重讀記憶體的最新座標
        # 2026-12-11:一律從飼料「實際位置」拖。豬蓋在飼料上時拖到的是豬,以前假設飼料到了目的地,之後都從空地拖。
        if mine is not None and struct.unpack("<Q", read(pen.p, mine + mp.PARENT_OFF, 8))[0] & mp._PTR != layer:
            mine = None                   # 已經從地上消失
        if mine is None:
            end = time.time() + (DROP_WAIT if attempt == 0 else 0)      # 剛買的要等它落地
            while True:
                mine = next((f for f in foods_on_ground(pen, addr) if f not in had), None)
                if mine is not None or time.time() > end:
                    break
                time.sleep(0.3)
        if mine is not None:
            pos = still(pen, mine)
        elif attempt == 0:
            pos = (FOOD_DROP[0] - C.set_view(x < C.EDGE, layer), FOOD_DROP[1])
        else:
            r = ate()                     # 地上找不到新飼料(被吃掉或讀不到)→ 不亂拖空地
            if r:
                return r
            break
        # 2026-12-24:買了飼料牠才睡著 → 切頁叫醒再拖
        if pig.get("linked") and pen.asleep(addr) and rewake():
            continue
        stuck = stuck + 1 if spot and abs(pos[0] - spot[0]) + abs(pos[1] - spot[1]) < 8 else 0
        spot = pos
        # x, pos = 右頁座標。切到豬那一頁;飼料不在那一頁時先在飼料那頁拖到兩頁重疊區,下一輪再拖過去。
        shift = C.set_view(x < C.EDGE, layer)
        if not 40 <= pos[0] + shift <= 860:  # 太靠螢幕邊緣也抓不到(切頁後飼料回到落點 x=450,左頁看剛好在 900)
            shift = C.set_view(not x < C.EDGE, layer)
        # 2026-12-15:抓飼料堆上「沒有被豬身體蓋住」的那一點(豬的 sprite 畫在飼料上面,按到的會是豬)。
        # 全部都被蓋住 → 醒著的豬會走開,等幾秒再抓;還是蓋住才照舊輪流換點。
        try:
            bodies = [pen.pos(a) for a in [addr] + other_addrs if a]
        except Exception:                 # noqa: BLE001
            bodies = []
        free = [g for g in GRABS if not covered((pos[0] + g[0], pos[1] + g[1]), bodies)]
        if not free and mine is not None:
            time.sleep(COVER_WAIT)
            try:
                pos = pen.pos(mine)
                bodies = [pen.pos(a) for a in [addr] + other_addrs if a]
            except Exception:             # noqa: BLE001
                pass
            free = [g for g in GRABS if not covered((pos[0] + g[0], pos[1] + g[1]), bodies)]
            if not free and rewake():  # 2026-12-24:還是蓋住(多半壓著睡著了)→ 切頁讓豬換位置
                continue
        grab = free[0] if free else GRABS[stuck % len(GRABS)]   # 沒動就換飼料堆的其他位置抓
        src = (round(pos[0] + shift + grab[0]), pos[1] + grab[1])
        # 放在遠離其他「醒著」的豬那一側,減少被搶食(2026-12-15:原本只看最近一頭、固定偏 40px)。
        # 睡著的豬不會搶,但也不要把飼料丟到牠身下(會被壓住拖不動)。
        ox = 0
        try:
            awake = [pen.pos(a) for a in other_addrs if not pen.asleep(a)]
            sleepy = [pen.pos(a) for a in other_addrs if pen.asleep(a)]
            def score(o):
                pt = (x + o, y + 10)
                if covered(pt, sleepy):
                    return -1e9
                d = min(((pt[0] - bx) ** 2 + (pt[1] - by) ** 2 for bx, by in awake), default=1e9)
                return min(d, 200 ** 2)  # 已離 200px 以上就夠了,偏移越小越好
            if awake or sleepy:
                ox = max(DROP_OX, key=lambda o: (score(o), -abs(o)))
        except Exception:                 # noqa: BLE001
            pass
        dst = (round(max(40, min(860, x + shift + ox))), max(660, min(1180, y + 10)))
        if bubbles:
            weights = {n: r.get("weight") for n, r in M.rows(pen.p, pen.regs).items()}
        C.adb("shell", "input", "swipe", *map(str, src), *map(str, dst), "600")
        watch = bubble_log.Watch(C.screen)    # 2026-12-16:截泡泡圖對照增重級距
        end = time.time() + EAT_WAIT
        while time.time() < end:
            time.sleep(1.5)
            r = ate(watch)
            if r:
                return r
        watch.stop()
    r = ate()
    if r:
        return r
    why = "飼料被豬蓋住拖不動" if stuck >= 2 else "飼料拖到牠旁邊但整欄都沒有豬吃(多半在睡)"
    # 2026-12-15:下一輪幾乎都餵得到 → 連續 FEED_AI 輪(4 小時內)都失敗才叫醒 AI
    n = soft_retry.bump(f"feed:{pig['no']}")
    if n >= FEED_AI:
        ai(f"餵 {tag}:{why};飼料可能還在地上,不要再買(連續 {n} 輪餵不到)")
    else:
        say(f"餵食延後 {tag}:{why};飼料可能還在地上,不要再買(第 {n} 次,下次自動巡場再看)")
    return "none"


def main():
    """包一層:不管 _main 怎麼結束(回 2、丟例外),都盡量讓遊戲停在小屋。
    2026-12-15:巡場每次都會進放牧場(拉回/數頭數),中途出錯(讀記憶體失敗等)就直接結束,畫面會一直停在放牧場。"""
    code = 2
    mumu_mem.FAST = True                      # 這支和 pasture.py 裡的等待都是看時間,掃描快慢不影響
    try:
        code = _main()
        return code
    finally:
        if not mumu_mem.FAST:                  # 只是變慢,不影響結果;hourly.py 記下來,一直這樣 health.py 會警告
            say("掃記憶體退回慢的讀法(mumu_mem.read_many)")
        if not DRY and "--ensure-pen" not in sys.argv:
            try:
                global FEEDING_RANCH
                FEEDING_RANCH = False
                if not to_pen():
                    say("結束前回不到小屋,畫面可能還在放牧場或有視窗")
            except Exception:                  # noqa: BLE001
                pass


def event_now():
    """→ (現在開著、已經報名的活動, 快開始還沒報名的那場的開始時間);沒有 → None。讀不到 → 當作沒有活動。"""
    try:
        import event_plan
        return event_plan.current(ACCOUNT), event_plan.waiting(ACCOUNT)
    except Exception as e:                # noqa: BLE001
        say(f"活動狀態讀不到({str(e)[:60]})→ 照平常巡場")
        return None, None


def _main():
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--ensure-pen", action="store_true", help="只確認畫面回到乾淨的小屋就結束(hourly 逾時殺掉 routine 後用)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-ship", action="store_true")
    ap.add_argument("--no-feed", action="store_true")
    ap.add_argument("--test-feed", type=int, help="測試用:不管可不可餵,給這頭(farm no)一份雜糧")
    ap.add_argument("--stay", type=float, default=0, help="接下來幾分鐘內會餓的豬都等牠餓了再餵(自動巡場用;不加 = 只等 3 分鐘內的)")
    a = ap.parse_args()
    DRY = a.dry_run
    stay_until = time.time() + a.stay * 60
    feed_until = stay_until + FEED_TAIL if a.stay else float("inf")
    user = False                            # 等豬時使用者切到別頁在用 → True,這輪收手
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
    C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
    global TPL_YES, TPL_TRUCK
    TPL_YES = C.imread(os.path.join(C.TPL, "btn_yes.png"))
    TPL_TRUCK = C.imread(os.path.join(C.TPL, "truck.png"))

    if a.ensure_pen:
        return 0 if to_pen() else 2
    if not to_pen():
        ai(f"不在乾淨的豬豬小屋畫面(有不認得的視窗?)→ 看 {SHOT}")
        return 2
    ranch = []
    try:
        pen = Pen()
        if not layout_ok(pen):
            return 1
        if R.owned():                      # 放牧場:拉回完成的、送出需要的、餵裡面的豬(結束時停在小屋)
            try:
                ranch = R.cycle(say, ai, None if a.no_feed else lambda qs: feed_in_ranch(pen, qs), DRY)
            except RuntimeError as e:
                ai(f"放牧場:{e}")
            if not to_pen():
                ai(f"放牧後回不到小屋 → 看 {SHOT}")
                return 2
        else:                              # 2026-12-13:狀態檔沒記放牧場也要數(賺錢號有 1 頭在放牧場,飼養頭數 6/6 卻只數到 5 → 一直進貨失敗)
            try:                           # 只數頭數,不拉回、不餵
                ranch = R.ranch_pigs()
            except RuntimeError:
                ranch = []
            if not to_pen():
                ai(f"數放牧場後回不到小屋 → 看 {SHOT}")
                return 2
        pigs, wood = pen.pigs()
    except Exception as e:                # noqa: BLE001
        ai(f"讀記憶體失敗:{e}")
        return 2
    st = load_state()
    parents = {p.get("no") for p in st.get("pigs", []) if isinstance(p, dict) and p.get("parent_for")}

    say(f"{time.strftime('%H:%M')} {'BLUE' if IS_BLUE else '賺錢號'} 小屋 {len(pigs)} 頭"
        f"{'(木屑地板)' if wood else ''}")
    sick = [q for q in pigs if q["sick"]]
    if sick:                               # 2026-12-09:病豬直接自動出貨(會傳染),之後照常巡
        for q in sick:
            q = dict(q, breed={"name": "病豬"})
            if not ship(pen, q):
                ai(f"病豬 ({q['x']},{q['y']}) 自動出貨失敗 → 照共用規則手動出貨,之後再跑一次 routine.py")
                return 0
            if not DRY and not to_pen():
                ai(f"出貨病豬後回不到小屋 → 看 {SHOT}")
                return 2
        if not DRY:
            pigs, wood = pen.pigs()
        if any(q["sick"] for q in pigs):
            ai("出貨後記憶體還有病豬 → 看畫面")
            return 0
    for q in pigs:
        if q.get("status_odd"):
            ai(f"no{q['no']} 的 status={q['status']}(沒見過的值,可能是生病前兆或別的狀態)→ 開面板看一下,記到歷史紀錄")
    if not DRY and learn_new(pigs):
        pigs, wood = pen.pigs()
    groups = {}
    for q in pigs:
        if "no" not in q:
            ai(f"({q['x']},{q['y']}) 圖{q['tex']} 的豬對不到記憶體資料")
        elif not q.get("breed"):
            ai(f"no{q['no']} bType{q['bType']} 不在 pig_about.json")
        else:
            groups.setdefault(q["tex"], []).append(q)
            if q["breed"].get("unknown") and not DRY:
                new_event_pig(q)                   # 照樣用預設值餵/出貨,只是多叫 AI 去查資料
    known = [q for g in groups.values() for q in g]
    nonpicky = lambda q: q["breed"]["likes"] == ["不挑食"]

    def auto_ok(q, kind):
        """同貼圖好幾頭(分不出哪頭是哪筆):出貨要整組都可出貨;餵食要整組都不挑食且都可餵。"""
        g = groups[q["tex"]]
        if len(g) == 1 or q.get("linked"):   # linked = 用 sprite tag 對到了確定是哪頭
            return True
        if kind == "ship":
            return all(x["shippable"] for x in g)
        return all(nonpicky(x) and x["can_eat"] and (not x["shippable"] or x["no"] in held) for x in g)

    held = {}                              # 2026-12-22:長成但快餵滿 10 次的 {no: 品種名},先留著再餵(feed10.py)
    event, wait = event_now()              # 2027-01-01:現在開著的活動、快開始還沒報名的活動(event_plan.py)

    def hold_why(q):
        if q["no"] in parents or q.get("sick") or q["breed"].get("unknown"):
            return None
        if wait:
            return f"活動 {wait:%m-%d %H:%M} 開始,報名了再出貨(報名前出的不算)"
        if q.get("bType") in stamps():
            return None                    # 集章活動要的 → 長成就出貨
        if w := weight_plan(q) if q["no"] in HEAVY else None:
            return f"週任務要 {w['need']:.0f}kg,現在 {w['kg']:.1f}kg,繼續餵{w['food']}(約再 {w['stay']:.0f} 小時)"
        if q["sex"] == "♀" and (keep_routes(q.get("bType")) if IS_BLUE else True):
            return None                    # 會放進廣場配種的母豬不看售價(賺錢號的 ♀ 一律照舊)
        if any(guarded(g) for g in known):
            return None                    # 伊比利亞豬在養:少放一份飼料少一次被搶吃
        return feed10.hold(q, [f for f in q["breed"]["likes"] if f in FOOD_X], PRICE,
                           holding=sum(1 for n in held if n != q["no"]))

    def ship_sold(q):
        """出貨;餵滿 10 次的豬另外對一下有沒有真的拿到 +1000(長成後才吃的那幾次算不算)。"""
        global LAST_GAIN
        LAST_GAIN = None
        w = (pen.row(q["no"]) or {}).get("weight") if len(q.get("foods") or []) >= 10 else None
        r = ship_or_keep(pen, q)
        if r and w and LAST_GAIN:
            feed10.sold(q["no"], q["breed"]["name"], q["breed"]["price"], w, LAST_GAIN, time.strftime("%m-%d %H:%M"))
        return r

    if not DRY:                            # 2026-12-23:養老豬(old_pig.py)
        try:
            old_pig.sync({q["no"] for q in pigs + ranch if "no" in q})
            for q in known:
                if late := old_pig.overdue(q):
                    ai(late)
        except Exception as e:            # noqa: BLE001
            say(f"養老豬狀態更新失敗:{str(e)[:80]}")
    pick_boar(known + ranch)
    pick_starve(known, parents)
    pick_heavy(known, parents)
    tried = {q["no"] for q in known if q["shippable"]}
    if not a.no_ship:
        for q in [q for q in known if q["shippable"]]:
            if q["no"] in parents:
                say(f"保留配種用 {q['breed']['name']} no{q['no']}(可出貨)")
                continue
            if t := aging(q):
                say(f"養老豬 {q['breed']['name']} no{q['no']}:{t:%m-%d %H:%M} 變老豬,先不出貨")
                continue
            if not auto_ok(q, "ship"):
                ai(f"no{q['no']} {q['breed']['name']} 可出貨,但和別頭同圖分不出是哪頭")
                continue
            why = None if a.no_feed else hold_why(q)
            if why:
                held[q["no"]] = q["breed"]["name"]
                say(f"留著再餵 {q['breed']['name']} no{q['no']}:{why}")
                continue
            ship_sold(q)
            if not DRY and not to_pen():
                ai(f"出貨後回不到小屋 → 看 {SHOT}")
                return 2
        if not DRY:
            pigs, wood = pen.pigs()
            groups = {}
            for q in pigs:
                if "no" in q and q.get("breed"):
                    groups.setdefault(q["tex"], []).append(q)
            known = [q for g in groups.values() for q in g]
    if a.test_feed:
        q = next(q for q in known if q["no"] == a.test_feed)
        feed(pen, q, "雜糧", [x["no"] for x in groups[q["tex"]]])
        to_pen()
        return 0
    if not a.no_feed:
        # 2026-12-10 改:每餵一頭就重讀記憶體(被搶吃的豬已經飽了就不再買);
        # 順序 = 飼料價格低 → 高(使用者 2026-12-10),同價先餵不挑食的(吃飽後不會搶挑食豬的飼料)。
        tries, skipped = {}, set()
        sleepers, wakes = {}, 0            # 在睡的豬先跳過,其他餵完再切頁叫醒(2026-12-24,以前是等 60 秒)
        guard_wait = 0                     # 2026-12-22:等會搶吃的豬變餓,已等幾次(每次 30 秒)
        hungry_waited = 0                  # 2026-12-22:等快餓的豬,已等幾秒(上限 HUNGRY_WAIT)
        clear_wait = 0                     # 2026-12-29:等會搶貴飼料的豬走開,已等幾秒(上限 CLEAR_WAIT)
        while True:
            if not DRY:
                pigs, wood = pen.pigs()
                groups = {}
                for q in pigs:
                    if "no" in q and q.get("breed"):
                        groups.setdefault(q["tex"], []).append(q)
                known = [q for g in groups.values() for q in g]
                pick_starve(known, parents)
            todo = []
            for q in known:
                if (q["shippable"] and q["no"] not in held and not aging(q)) or not q["can_eat"] or q["no"] in skipped \
                        or tries.get(q["no"], 0) >= 2:
                    continue
                food = pick_food(q)
                if not food:
                    continue
                if q.get("asleep") and q.get("linked"):
                    sleepers[q["no"]] = q
                    continue
                sleepers.pop(q["no"], None)
                # 2026-12-22:會搶吃的(guarded)、要增重的(heavy)先餵,其他照價格低 → 高
                todo.append((-2 if guarded(q) else -1 if heavy(q) else PRICE[food], 0 if nonpicky(q) else 1, q["no"], q, food))
            if not todo:
                # 再幾分鐘就餓的等牠一下,不然要再等一整輪;自動巡場等到這輪第 hourly.STAY_MIN 分鐘(--stay)。
                # 出貨、等別的程式讓每輪開始餵的時間不一樣,上一輪晚餵的,這一輪還差幾分鐘才餓(12-22~12-28 約三成因此錯過一整輪)
                nap = 0 if DRY else soon_hungry([q for q in known if q["no"] not in skipped and tries.get(q["no"], 0) < 2],
                                                min(max(HUNGRY_WAIT - hungry_waited, stay_until - time.time()), feed_until - time.time()), held)
                if nap and not (sleepers and nap > LONG_NAP and wakes < WAKE_MAX - 1):
                    hungry_waited += nap
                    time.sleep(nap)
                    if user_here(shot()):
                        user = True
                        say("使用者在用遊戲(等快餓的豬時切到別頁或開了視窗),這輪收手,剩下的下一輪做")     # hourly.py 看這行,後面也不碰畫面
                        break
                    if nap > LONG_NAP and not to_pen():       # 可能跳出通知
                        ai(f"等快餓的豬之後回不到小屋 → 看 {SHOT}")
                        return 2
                    continue
                if sleepers and wakes < WAKE_MAX and not DRY:
                    wakes += 1
                    if not wake_pen():
                        ai(f"切頁叫醒豬後回不到小屋 → 看 {SHOT}")
                        return 2
                    sleepers.clear()               # 迴圈開頭重讀,還在睡的會再列進來
                    continue
                for no, q in sleepers.items():
                    if tries.get(no, 0) >= 99:
                        continue
                    say(f"餵食延後 {q['breed']['name']} no{no}:睡覺中,切頁 {wakes} 次還在睡,沒買飼料(下次自動巡場再餵)")
                break
            if time.time() > feed_until:
                say("餵食延後 " + "、".join(f"{t[3]['breed']['name']} no{t[2]}" for t in todo) + ":這輪餵太久了,留到下一輪")
                break
            todo.sort(key=lambda t: t[:3])
            turn = todo[0] if DRY else next_to_feed(pen, todo, known)
            if turn is None and clear_wait < CLEAR_WAIT:
                clear_wait += 5
                time.sleep(5)
                continue
            _, _, no, q, food = turn or todo[0]
            if not auto_ok(q, "feed"):
                say(f"no{no} {q['breed']['name']} 可餵,但同圖的豬分不出是哪頭(下次再餵)")
                skipped.add(no)
                continue
            thief = [g for g in snatchers(known, food) if g["no"] != no and not (DRY and g["no"] in skipped)]
            if thief:
                if not DRY and guard_wait < GUARD_MARGIN * 2 and not any(g["can_eat"] for g in thief):
                    guard_wait += 1                # 牠再 1~2 分鐘就餓 → 等牠餓了先餵牠(最多約 3 分鐘)
                    time.sleep(30)
                    continue
                say(f"餵食延後 {q['breed']['name']} no{no}:{thief[0]['breed']['name']} no{thief[0]['no']} 還餓著會搶吃,先不放{food}(下次自動巡場再餵)")
                skipped.add(no)
                continue
            try:
                r = feed(pen, q, food, [x["no"] for x in groups[q["tex"]]])
            except RuntimeError as e:     # 切頁失敗:這頭跳過,不讓整個巡場中斷
                ai(f"餵 {q['breed']['name']} no{no}:{e}")
                r = "fail"
            if no in held and not DRY:     # 長成的豬有沒有吃(第一次是試驗,結果記在 feed10_state.json)
                feed10.result(no, held[no], r, time.strftime("%m-%d %H:%M"))
            if r == "asleep":              # 讀狀態到要餵之間睡著了 → 當作在睡的那批(最多再試 1 次)
                sleepers[no] = q
                tries[no] = tries.get(no, 0) + 1
                continue
            # 被搶吃 → 牠還餓的話可以再買一次;其他結果(吃到/沒人吃/沒確認框)這輪就不再餵牠
            tries[no] = tries.get(no, 0) + 1 if r == "stolen" else 99
            if DRY:
                skipped.add(no)
            if not DRY and not to_pen():
                ai(f"餵食後回不到小屋 → 看 {SHOT}")
                return 2
        if hungry_waited >= LONG_NAP:
            say(f"等快餓的豬 {hungry_waited / 60:.0f} 分鐘")
    # 2026-12-10:有些豬在巡場途中才長成(nType 晚一點才換)→ 餵完後重讀一次,新變成【可出貨】的就地出貨。
    # tried = 第一輪已經處理過的(出貨失敗的留給下次巡場,不在同一輪重試)。
    if not a.no_ship and not DRY and not user:
        pigs, wood = pen.pigs()
        groups = {}
        for q in pigs:
            if "no" in q and q.get("breed"):
                groups.setdefault(q["tex"], []).append(q)
        for q in [q for g in groups.values() for q in g if q["shippable"]]:
            if (q["no"] in tried and q["no"] not in held) or q["no"] in parents or aging(q):
                continue
            why = None if a.no_feed else hold_why(q)      # 還沒滿 10 次就繼續留;滿了(或不划算了)就出貨
            if why:
                if q["no"] not in held:
                    held[q["no"]] = q["breed"]["name"]
                    say(f"留著再餵 {q['breed']['name']} no{q['no']}:{why}")
                continue
            if not auto_ok(q, "ship"):
                say(f"no{q['no']} {q['breed']['name']} 剛長成,但和別頭同圖分不出是哪頭(下次巡場再出)")
                continue
            ship_sold(q)
            if not to_pen():
                ai(f"出貨後回不到小屋 → 看 {SHOT}")
                return 2
    # 收尾:最新狀態一覽(給 AI 寫報告用,不用再開面板)
    if not DRY and not user:
        n_seen = len(pigs)
        pigs, wood = pen.pigs()
        for _ in range(5):                # 2026-12-22 18:36 有一輪整個讀不到豬(清單空白)→ 確認在小屋後重讀
            if not n_seen or any("no" in q and q.get("breed") for q in pigs):
                break
            to_pen()
            time.sleep(3)
            pigs, wood = pen.pigs()
        if learn_new(pigs):               # 開頭沒讀到的,巡完再試一次(剛餵過、剛回小屋,遊戲多半才查過那幾種豬)
            pigs, wood = pen.pigs()
    if R.owned() or ranch:
        say(f"放牧場 {len(ranch)} 頭" + "".join(f";{R.name(q)} {R.label(q)}" for q in ranch))
    say("現況:")                          # 放牧中的豬也列(位置是放牧場畫面的座標)
    for q in sorted([q for q in pigs if "no" in q and q.get("breed")] + ranch, key=lambda q: q["no"]):
        b = q["breed"]
        picky = "/".join(b["likes"])
        eat = "可餵" if q["can_eat"] else f"{q['eat_in_min']}分後可餵"
        if not pick_food(q):
            eat = "已達標不再餵"
        if q["no"] in STARVE:             # hourly.py(event_stamps.coming)讀這一格
            eat = f"不餵→{M.breeds()[STARVE[q['no']]]['name']}"
        vac = "疫苗?" if q["vac_uncertain"] else ("疫苗✓" if q["vaccinated"] else "疫苗✗")
        say(f"  no{q['no']} {q['sex']} {b['name']}★{b['rare']} p{q['bType']} {vac}"
            f" ({q['x']},{q['y']}) {picky} 餵{b['fed_ok']}/{b['need']} {eat}"
            f" {'預計' + t.strftime('%m-%d %H:%M') if (t := aging(q)) else '【可出貨】' if q['shippable'] else '預計' + b['grown_eta']}"
            + (" 睡覺中" if q.get("asleep") else ""))
    for q in [q for q in pigs if "no" in q and q.get("breed")] + ranch:     # hourly.picky_cost 會讀這行來預留飼料錢
        if (f := grow_weight.failing(q)) and not q["shippable"]:
            say(f"養成目標 {q['breed']['name']} no{q['no']}:故意養成{(M.breeds().get(f) or {}).get('name', f'#{f}')}(圖鑑沒收集),只餵雜糧、"
                + ("體重不能到 160kg" if q["bType"] == 143 else "不放牧"))
        if t := weight_plan(q):
            b = q["breed"]
            base = min((PRICE[f] for f in b["likes"] if f in PRICE), default=0) * max(0, b["need"] - b["fed_ok"])
            say(f"體重目標 {b['name']} no{q['no']}{'(週任務)' if q['no'] in HEAVY else ''}:{t['kg']:.1f}/{t['need']}kg,"
                + (f"餵{t['food']},還要約 {max(0, t.get('pt', t['cost']) - base)}pt" + (f",長成後約再留 {t['stay']:.0f} 小時" if t.get("stay") else "")
                   if t["food"] else f"不追了({t['why']})"))
    if user:
        say("點數 讀不出(使用者在用)")
    elif not DRY:
        try:
            import pt_ocr
            pt = pt_ocr.read_pt(shot())
            say(f"點數 {pt}" if pt is not None else "點數 讀不出")
        except Exception as e:            # noqa: BLE001
            say(f"點數 讀不出({e})")
        if event and not a.no_ship:       # 活動看板寫著官方算的進度 → hourly.py 收(event_plan.note)
            try:
                import pen_label
                say("看板 " + pen_label.board(shot()))
            except Exception as e:        # noqa: BLE001  讀不到就照自己的出貨紀錄算
                print(f"看板讀不出({str(e)[:80]})")
    say(f"結果:需要AI {len(need_ai)} 項(見上面「需要AI:」行)" if need_ai else "結果:全部完成,沒有需要AI的事。")
    return 0


if __name__ == "__main__":
    sys.exit(main())


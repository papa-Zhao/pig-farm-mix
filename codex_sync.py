r"""圖鑑自動化(2026-12-09,省 AI token;2026-12-15 起賺錢號也用:--acct money + MUMU_DEV=127.0.0.1:16416)。

對每個「剛出貨、還沒有圖」的 pNo:
  開 豬豬圖鑑 → 點卷標 → 翻頁 → 點該格再按 X(清掉 NEW)→ 截圖 → 裁成透明背景 PNG → 存 codex_img\<pNo>.png → 回小屋。
平常由日報的 daily_prep.py site 跑(兩帳號、lock 都由它處理);傳上網站是 event_new.py page,勾「已收集」是 codex_web_sync.py(2026-12-29)。

用法(在遊戲資料夾;記得先有 busy.lock):
    python codex_sync.py            處理 codex_pending.json 裡還沒有圖的 pNo(routine.py 出貨成功時會自動記)
    python codex_sync.py 140 901    手動指定 pNo(例如手動出貨的病豬 901)
    --dry-run                       只印每個 pNo 的 卷/頁/格,不點

做完的 pNo 自己記進 farm_state.json 的 codex_img(賺錢號:codex_done_money.json),之後不再處理。
圖鑑已收錄(codex_scan.py)但 codex_img\ 沒有圖的豬也會一起補裁(codex_missing.py,2026-12-24)。
結束代碼:0 = 全部成功(或沒事做);1 = 有失敗的格子(畫面印原因);2 = 不在遊戲/回不到小屋。
"""
import argparse, json, os, sys, time
import cv2
import numpy as np

import clean as C
import codex_missing

HERE = C.HERE
STATE = os.path.join(HERE, "farm_state.json")
PENDING = os.path.join(HERE, "codex_pending.json")
# 2026-12-15(使用者指定):賺錢號也處理圖鑑(--acct money,MUMU_DEV=127.0.0.1:16416)。
# 賺錢號:清 NEW、確認已收錄;圖只在 codex_img\<pNo>.png 還沒有時才存(網站圖兩帳號共用);
# 做完的 pNo 由本程式自己記進 codex_done_money.json(網站「已收集」由日報 3a3 codex_web_sync.py 寫)。
MONEY_PENDING = os.path.join(HERE, "codex_pending_money.json")
MONEY_DONE = os.path.join(HERE, "codex_done_money.json")


def money_done():
    """賺錢號已處理過的 pNo;第一次用時以 codex_money.json(codex_scan)已收錄的當起點。"""
    d = load_json(MONEY_DONE, None)
    if d is None:
        d = sorted({int(x["pNo"]) for x in load_json(os.path.join(HERE, "codex_money.json"), {}).get("collected", [])
                    if x.get("pNo") is not None})
        json.dump(d, open(MONEY_DONE, "w", encoding="utf-8"))
    return {int(x) for x in d}
ABOUT = os.path.join(HERE, "pig_about.json")
OUTDIR = os.path.join(HERE, "codex_img")
SHOT = os.path.join(HERE, "captures", "codex_sync.png")

CODEX_TAB, PEN_TAB = (785, 205), (335, 205)
NEXT_PAGE = (840, 770)
CLOSE_X = (808, 368)
# 卷標在 y≈1350:卷 1~3 一開始就看得到;4~6 要把卷標列往左滑(2026-12-09 實測:滑完 卷4/5/6 在 x≈100/320/530)
TAB_X = {1: 120, 2: 320, 3: 540}
TAB_SCROLLED_X = {4: 100, 5: 320, 6: 530}
TAB_Y = 1350
SLOT_XS, SLOT_YS = (115, 465), (370, 648, 925)     # 同 codex_crop.ps1:每格 345x222
SPECIAL_LIST = {901: (6, 1, 6)}                      # 病豬不在 pig_about.json(使用者 2026-12-08 記:圖鑑 6-1-6)


def load_json(path, default):
    try:
        return json.load(open(path, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def note_done(money, nos):
    """裁好的記下來。BLUE 記在巡場的狀態檔(呼叫時有 lock,巡場不會同時寫)。"""
    if money:
        json.dump(sorted(nos), open(MONEY_DONE, "w", encoding="utf-8"))
        json.dump([p for p in load_json(MONEY_PENDING, []) if int(p) not in nos], open(MONEY_PENDING, "w", encoding="utf-8"))
        return
    import hourly
    st = load_json(STATE, None)
    if st:                                             # 讀不到就不寫:整份狀態比這個名單重要
        st["codex_img"] = [*st.get("codex_img", []), *sorted(nos - set(st.get("codex_img", [])))]
        hourly.dump_state(STATE, st)


def pig_table():
    about = load_json(ABOUT, {})
    cols = about.get("cols", [])
    i_name, i_list = cols.index("name"), cols.index("list")
    out = {}
    for row in about.get("pigs", []):
        v, p, s = (int(x) for x in str(row[i_list]).split())
        out[row[0]] = (row[i_name].replace("/", ""), (v, p, s))
    for no, loc in SPECIAL_LIST.items():
        out.setdefault(no, (f"病豬", loc))
    return out


def tap(xy, wait=1.2):
    C.tap(*xy)
    time.sleep(wait)


def swipe(x1, y1, x2, y2, ms=400, wait=1.0):
    C.adb("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))
    time.sleep(wait)


STAR_BGR = ((126, 126, 234), (127, 191, 212))          # 星等的星星:紅(有)/ 米黃(沒有)


def star_mask(box, bg, up):
    """格子上方 up 列裡、上一排星星的像素(含跟背景混色的邊)。只認星星大小的色塊,不動豬身上的顏色。"""
    out = np.zeros(box.shape[:2], bool)
    zone = box[:up].astype(float)
    for c in STAR_BGR:
        d = np.array(c, float) - bg
        t = ((zone - bg) @ d) / (d @ d)                # 0 = 背景色,1 = 星星色
        off = np.linalg.norm(zone - bg - np.clip(t, 0, 1)[..., None] * d, axis=2)
        n, lab, st, _ = cv2.connectedComponentsWithStats(((off < 22) & (t > .12)).astype(np.uint8), connectivity=4)
        for i in range(1, n):
            w, h = st[i, 2], st[i, 3]
            if 12 <= w <= 32 and 8 <= h <= 32 and ((lab == i) & (t > .85)).sum() >= 60:
                out[:up] |= lab == i
    return out


def crop_slot(img, slot, tol=40):
    """切 345x222 的格子,從四邊洪水填掉背景色(格子左上 (3,3) 那色),裁到豬的範圍,回傳 BGRA。
    2026-12-22:高帽子會超出格子上緣(#117 妖精豬帽頂被切平)→ 往上多看 up 像素,
    只留跟格子內連在一起的東西(上一排的星星、豬腳不算)。codex_crop.ps1 沒改,手動裁高帽子的豬會被切到。
    2026-12-29:寬的豬會超出左右(#1221 三個頭:鼻子被切平,鼻尖還跑進隔壁 #1215 的圖)→ 左右各多看 side 像素,大半在格子外的不要。"""
    col, row = (slot - 1) % 2, (slot - 1) // 2
    up = 30 if row == 0 else 55                        # 第 1 排上面是標題列(y≈335),只能多看 30
    side = 24
    x0, y0 = SLOT_XS[col] - side, SLOT_YS[row]
    box = img[y0 - up:y0 + 222, x0:x0 + 345 + 2 * side].astype(int)
    bg = box[up + 3, side + 3]
    near = (np.abs(box - bg).sum(axis=2) <= tol).astype(np.uint8)
    _, lab = cv2.connectedComponents(near, connectivity=4)
    edge = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    edge.discard(0)
    is_bg = np.isin(lab, list(edge)) & (near == 1)
    if row:                                            # 高帽子會碰到上一排的星星(#210 廚師豬)→ 先拿掉星星
        is_bg |= star_mask(box, bg, up)
    n, obj = cv2.connectedComponents((~is_bg).astype(np.uint8), connectivity=8)
    is_bg |= ~np.isin(obj, np.unique(obj[up:]))        # 整塊都在格子上面的不是這隻豬
    size, own = (np.bincount(x.ravel(), minlength=n) for x in (obj, obj[:, side:side + 345]))
    is_bg |= (own * 2 < size)[obj]                     # 大半在格子左右外面的是隔壁的豬或翻頁箭頭
    alpha = np.where(is_bg, 0, 255).astype(np.uint8)
    ys, xs = np.where(~is_bg)
    out = np.dstack([box.astype(np.uint8), alpha])
    if len(xs):
        out = out[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return out


def looks_collected(bgra):
    """沒收集的格子是一整塊灰色剪影(幾乎沒有亮度變化);收集了有輪廓線和色塊。"""
    a = bgra[:, :, 3] > 0
    if a.sum() < 500:
        return False
    gray = cv2.cvtColor(bgra[:, :, :3], cv2.COLOR_BGR2GRAY)[a]
    return float(gray.std()) > 18


MAX_FILL = 0.85        # 正常的豬最多佔格子 74%;彈窗或別的畫面蓋住時是 95~100%


def covered(bgra):
    """整格都不透明 = 裁到彈窗/別的畫面(2026-12-20 #3 #26 #35 #48 就這樣存成壞圖)。"""
    return (bgra[:, :, 3] > 0).mean() > MAX_FILL


def goto_page(vol, page):
    """開圖鑑翻到該頁。成功 True;圖鑑開不起來(彈窗關不掉)→ None;翻不到那頁 → False。"""
    if C.goto_tab("codex") is None:
        return None
    if vol in TAB_X:
        tap((TAB_X[vol], TAB_Y), 1.5)
    else:
        swipe(800, TAB_Y, 200, TAB_Y)
        tap((TAB_SCROLLED_X[vol], TAB_Y), 1.5)   # 點卷標會回到該卷第 1 頁(實測)
    return all(turn_page(C.screen, lambda: tap(NEXT_PAGE, 1.0)) for _ in range(page - 1))


def page_area(img):
    return img[SLOT_YS[0]:SLOT_YS[2] + 222, SLOT_XS[0]:SLOT_XS[1] + 345].astype(np.int16)


def turn_page(shot, tap_next, tries=3):
    """按下一頁,確認 6 格的內容真的變了才算;沒變先多等一下(畫面慢),還是沒變才再按一次。翻不動 → False。
    2026-12-22:有一次翻頁沒按到,把上一頁的 #39 珍豬存成 #63 競速豬。codex_scan.py 也用這個。"""
    before = shot()
    for _ in range(tries):
        tap_next()
        for _ in range(2):
            now = shot()
            if before is not None and now is not None and np.abs(page_area(now) - page_area(before)).mean() > 3:
                for _ in range(8):                 # 2026-12-25:翻頁動畫還沒停就算翻好 → 下一次按被吃掉,整卷錯一頁
                    last, now = now, shot()
                    if last is not None and now is not None and np.abs(page_area(now) - page_area(last)).mean() < 0.5:
                        return True
                    time.sleep(0.2)
                return False
            time.sleep(1)
    return False


def same_as_other(bgra, no):
    """跟別隻豬已存的圖幾乎一樣 = 翻錯頁。回傳那隻的 pNo 或 None。"""
    base = os.path.join(HERE, "codex_img")
    for f in os.listdir(base):
        n = f[:-4]
        if f.endswith(".png") and n.isdigit() and int(n) != no:
            im = cv2.imdecode(np.fromfile(os.path.join(base, f), np.uint8), cv2.IMREAD_UNCHANGED)
            if im is not None and im.shape == bgra.shape and np.abs(im.astype(np.int16) - bgra).mean() < 3:
                return int(n)
    return None


def shoot_slot(vol, page, slot):
    """開那一格再關掉(清 NEW)→ 回傳 (截圖, 裁好的圖);中途被彈窗蓋住就關掉重來,3 次都不行 → (最後截圖, None)。"""
    img = None
    for _ in range(3):
        r = goto_page(vol, page)
        if r is None:                                  # 圖鑑開不了(goto_tab 已試過 5 次)
            return C.screen(), None
        if not r:                                      # 翻不到那頁(多半是中途跳視窗)→ 重來
            img = C.screen()
            continue
        cell = ((slot - 1) % 2, (slot - 1) // 2)
        tap((SLOT_XS[cell[0]] + 170, SLOT_YS[cell[1]] + 110), 1.5)     # 開詳細 → 按 X 才會清掉 NEW
        tap(CLOSE_X, 1.2)
        img = C.screen()
        if img is None or C.popup(img) is not None or not C.tab_on(img, "codex"):
            continue                                   # 下一次 goto_page 會先關彈窗
        bgra = crop_slot(img, slot)
        if not covered(bgra):
            return img, bgra
    return img, None


def main():
    global OUTDIR, SHOT
    ap = argparse.ArgumentParser()
    ap.add_argument("pnos", nargs="*", type=int)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="測試用:已有圖的 pNo 也處理")
    ap.add_argument("--out-dir", default=OUTDIR, help="測試用:圖存到別的資料夾")
    ap.add_argument("--acct", choices=["blue", "money"], default="blue")
    a = ap.parse_args()
    OUTDIR = a.out_dir
    money = a.acct == "money"
    if money:                                          # 日報兩台一起跑,截圖不要互相蓋掉
        SHOT = SHOT.replace("codex_sync", "codex_sync_money")
    if money != (C.DEVICE == "127.0.0.1:16416"):
        print(f"需要AI:--acct {a.acct} 和裝置 {C.DEVICE} 對不起來(賺錢號要設 MUMU_DEV=127.0.0.1:16416)")
        return 2
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)

    if money:
        have = money_done()
        pend = [int(x) for x in load_json(MONEY_PENDING, [])]
    else:
        have = {int(x) for x in load_json(STATE, {}).get("codex_img", [])}
        pend = [int(x) for x in load_json(PENDING, [])]
    # 2026-12-24:圖鑑已收錄但沒有圖的(手動出貨、拍賣,沒登記到)也補裁,不管 have 有沒有它
    lost = codex_missing.missing(a.acct)
    todo = []
    # 2026-12-22:--force 有指定 pNo 時只做那幾頭(pending 會累積全部做過的,一起重裁要 14 分鐘)
    for no in (a.pnos if a.force and a.pnos else a.pnos + pend + lost):
        if (a.force or no not in have or no in lost) and no not in todo:
            todo.append(no)
    if not todo:
        print("圖鑑:沒有要處理的新豬。")
        return 0

    table = pig_table()
    jobs, bad = [], []
    for no in todo:
        if no not in table:
            bad.append(f"pNo{no} 不在 pig_about.json → 要 AI 自己找圖鑑位置")
            continue
        jobs.append((no, *table[no]))
    jobs.sort(key=lambda j: (j[2][0], j[2][1]))      # 同卷同頁連著做,少翻頁
    for j in jobs:
        print(f"待處理 pNo{j[0]} {j[1]} → 第{j[2][0]}卷 第{j[2][1]}頁 第{j[2][2]}格")
    if a.dry_run:
        return 0

    done = []
    for no, name, (vol, page, slot) in jobs:
        img, bgra = shoot_slot(vol, page, slot)
        if img is not None:
            C.imwrite(SHOT, img)
        if bgra is None:
            bad.append(f"pNo{no} {name}:圖鑑被別的畫面蓋住或翻不到那一頁,沒存圖 → 看 {SHOT}")
            continue
        if not looks_collected(bgra):
            bad.append(f"pNo{no} {name}:第{vol}卷{page}頁第{slot}格看起來還是灰色剪影(沒收集?或翻錯頁)→ 看 {SHOT}")
            continue
        if (other := same_as_other(bgra, no)) is not None:
            bad.append(f"pNo{no} {name}:裁到的圖跟 pNo{other} 一模一樣(翻錯頁?),沒存圖 → 看 {SHOT}")
            continue
        out = os.path.join(OUTDIR, f"{no}.png")
        if money and os.path.exists(out):              # 網站已有這張圖(BLUE 做過)→ 只清 NEW、記完成
            print(f"圖鑑(賺錢號){name} pNo{no}:第{vol}卷{page}頁第{slot}格 已收錄,圖已存在不重裁")
            done.append(no)
            continue
        os.makedirs(OUTDIR, exist_ok=True)
        cv2.imencode(".png", bgra)[1].tofile(out)
        print(f"圖鑑 {name} pNo{no}:第{vol}卷{page}頁第{slot}格 → {out} ({bgra.shape[1]}x{bgra.shape[0]})")
        done.append(no)

    img = C.goto_tab("pen")   # 回豬豬小屋(路上的彈窗會關掉)
    ok_pen = img is not None
    img = img if ok_pen else C.screen()
    if img is not None:
        C.imwrite(SHOT, img)
    if done and a.out_dir == os.path.join(HERE, "codex_img"):      # 測試用 --out-dir 不記
        note_done(money, have | set(done))
    for b in bad:
        print("需要AI:" + b)
    if not ok_pen:
        print(f"需要AI:圖鑑處理完回不到小屋 → 看 {SHOT}")
    return 2 if not ok_pen else (1 if bad else 0)


if __name__ == "__main__":
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
    C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
    sys.exit(main())


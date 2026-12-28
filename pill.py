r"""生產藥:懷孕中的母豬餵藥,指定小豬性別(2026-12-23 使用者要求;breed.py、codex_breed.py 共用)。
實測(2026-12-23):道具設備 → 豬豬廣場分頁,公 / 母藥各 500pt;廣場左上角有庫存圖示(沒庫存的不顯示),
  拖到懷孕中的母豬身上 → 「生產藥 母 要給嗎?」→ 好。懷孕途中就能餵,記憶體 drugNo 從 0 變成非 0(母藥 = 1)。
選性別:
  賺錢號、借公豬配新圖鑑 → 母(母豬之後還能借公豬繼續配);黑豬的親代 #800 → 補公母還缺的那一邊(codex_breed.pill_sex)
  雜種豬(breed.py)    → mix_gender():兩頭雜種互配 → 母(精英 ♀ 才能再配純種豬);其他補雜種豬比較缺的那一邊,一樣多就公母輪流
沒庫存就自己買一個(買完至少留 RESERVE)。
"""
import os, time

import breed

PRICE, RESERVE = 500, 2000
SAME = 0.97                     # 購買視窗品名:公、母只差一個字,認錯的分數有 0.916(2026-12-23)
AFTER_MIN = 11                  # 配對後前 10 分鐘公母還黏在一起,過了才餵
FAIL_AI = 3
NAME = {"f": "母", "m": "公"}
ICONS = (20, 290, 400, 395)     # 廣場左上角道具列 x0, y0, x1, y1
YES, NO = (318, 890), (580, 890)
TILE = {"f": (280, 715), "m": (618, 715)}       # 道具設備 → 豬豬廣場分頁
TAB, BUY, OK, DLG_X, PANEL_X = (340, 470), (590, 1188), (450, 1005), (740, 575), (745, 340)


def mix_gender(st, p, pen=(), got=None):
    """雜種豬計畫裡 p 這頭 ♀ 的這一胎要公還是母(2026-12-29 改;pen = 小屋裡的豬,見 breed.pen_mate)。
    兩頭雜種互配 → 純種豬收集到以前都生母的:20% 是精英豬,精英 ♀ 才能再配純種豬,不是精英的也能接著配。
    肉色 ♀ 生的雜種也是肉色 → 還缺野家混合豬就生母的(之後借公的野豬,100%)。
    其他看雜種豬缺哪邊(等對象的、小屋在養的、別頭懷著的都算);一樣多就跟上次相反(第一次給母)。"""
    got = breed.B.collected() if got is None else got
    if breed.is_mix(p["bType"]):
        if got and 163 not in got:
            return "f"
    elif got and breed.SKIN not in got and breed.skin(p["bType"]) and not any(q[1] == "♀" and q[3] == 1 for q in pen):
        return "f"
    carry = [x.get("pill") for x in st["pigs"] if x is not p and x.get("paired") and x.get("pill_for") == x["paired"]
             and not x.get("born") and not breed.is_mix(x["bType"])]
    m, f = (len(breed.waiting(st, s, True)) + sum(q[1] == s and breed.is_mix(q[3]) for q in pen) + carry.count(g)
            for s, g in (("♂", "m"), ("♀", "f")))
    if m != f:
        return "m" if m < f else "f"
    return "m" if st.get("last_pill") == "f" else "f"


def match(C, img, name, box):
    """→ (分數, 中心 x, 中心 y)。彩色比對(公、母藥只差顏色)。"""
    import cv2
    x0, y0, x1, y1 = box
    t = C.imread(os.path.join(C.TPL, name))
    _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[y0:y1, x0:x1], t, cv2.TM_CCOEFF_NORMED))
    return v, x0 + loc[0] + t.shape[1] // 2, y0 + loc[1] + t.shape[0] // 2


def buy(RT, g):
    """買一個 g 藥,買完回廣場。成功 → "ok";點數不夠 → "poor";畫面對不上 → "fail"。"""
    C = RT.C
    pt0 = RT.pt_now()
    if pt0 is None or pt0 - PRICE < RESERVE:
        return "poor"
    for xy in ((110, 205), (450, 705), TAB, TILE[g]):       # 養殖中心 → 道具設備 → 豬豬廣場 → 品項
        C.tap(*xy)
        time.sleep(2.5)
    img = C.screen()
    ok = img is not None and match(C, img, f"pill_buy_{g}.png", (380, 600, 760, 760))[0] >= SAME
    if ok:
        C.tap(*BUY)
        time.sleep(2.5)
        C.tap(*OK)
        time.sleep(2)
    img = C.screen()
    if img is not None and match(C, img, f"pill_buy_{g}.png", (380, 600, 760, 760))[0] >= SAME:
        C.tap(*DLG_X)
        time.sleep(1.5)
    C.tap(*PANEL_X)
    time.sleep(1.5)
    pt1 = RT.pt_now()
    C.goto_tab("plaza")
    time.sleep(1)
    return "ok" if ok and pt1 is not None and pt0 - pt1 == PRICE else "fail"


def give(RT, pz, no, g):
    """把 g 藥拖給母豬 no(呼叫端要在廣場分頁)。→ (結果, 有沒有新買)。
    結果:ok / poor(沒庫存、點數不夠)/ fail(沒跳出視窗或記憶體沒記下)。"""
    C, bought = RT.C, False
    icon = lambda: match(C, C.screen(), f"pill_{g}.png", ICONS)
    v, ix, iy = icon()
    if v < 0.92:
        r = buy(RT, g)
        if r != "ok":
            return r, False
        bought = True
        v, ix, iy = icon()
        if v < 0.92:
            return "fail", bought
    a = pz.sprites().get(no)
    if a is None:
        return "fail", bought
    pz.view(a, 450 - pz.pos(a)[0])
    tgt = lambda: (min(870, max(30, pz.pos(a)[0] + pz.shift(a))), pz.pos(a)[1] + 20)
    pz.touch("DOWN", ix, iy)
    time.sleep(0.4)
    for i in range(1, 9):
        x, y = tgt()
        pz.touch("MOVE", ix + (x - ix) * i / 8, iy + (y - iy) * i / 8)
        time.sleep(0.08)
    x, y = tgt()
    pz.touch("MOVE", x, y)
    pz.touch("UP", x, y)
    time.sleep(2)
    img = C.screen()
    C.imwrite(os.path.join(C.HERE, "captures", "pill_ask.png"), img)
    if match(C, img, "pill_done.png", (280, 650, 620, 740))[0] >= 0.85:      # 「已經吃過藥了」(藥不會扣)
        C.tap(450, 895)
        time.sleep(1.5)
        return "ok", bought
    if match(C, img, "pill_ask.png", (380, 730, 700, 850))[0] < 0.85:
        return "fail", bought
    icon_px = img[670:800, 220:345].astype(int)         # 視窗裡的膠囊:紅 = 母、藍 = 公
    b, r = icon_px[:, :, 0], icon_px[:, :, 2]
    red, blue = int(((r > 200) & (b < 140)).sum()), int(((b > 180) & (r < 140)).sum())
    if ("f" if red > blue else "m") != g:
        C.tap(*NO)
        time.sleep(1.5)
        return "fail", bought
    C.tap(*YES)
    for _ in range(3):
        time.sleep(2)
        if (pz.rows().get(no) or {}).get("drugNo") not in (None, "", "0"):
            return "ok", bought
    return "fail", bought


def medicate(RT, pz, st, rows, gender, late=lambda: False):
    """st["pigs"] 裡懷孕中、還沒餵藥的母豬餵藥。gender(這頭母豬) → "f" / "m"。回傳要印的行(rows 的 drugNo 一併更新)。"""
    out = []
    for p in st["pigs"]:
        row = rows.get(p["no"])
        if (late() or p["sex"] != "♀" or not p.get("paired") or breed.minutes(p["paired"]) < AFTER_MIN
                or p.get("pill_for") == p["paired"]         # 2026-12-24 no282:餵過了,記憶體卻讀到沒餵的舊資料
                or not row or row.get("isPair") != "1" or row.get("drugNo") != "0"):
            continue
        g, tag = gender(p), f"{p['name']} no{p['no']} ♀"
        r, bought = give(RT, pz, p["no"], g)
        cost = f"(買藥 -{PRICE}pt)" if bought else ""
        if r == "ok":
            row["drugNo"] = "1"
            st["last_pill"] = p["pill"] = g
            p["pill_for"] = p["paired"]           # 這一胎餵過了(借公豬的母豬會再配,換一胎要重餵)
            p.pop("pill_fail", None)
            out.append(f"自動配種:{tag} 餵了生產藥({NAME[g]}){cost}")
        elif r == "poor":
            out.append(f"自動配種:{tag} 沒有生產藥({NAME[g]}),點數不夠買(要留 {RESERVE}),這胎不指定性別")
            break
        else:
            p["pill_fail"] = p.get("pill_fail", 0) + 1
            out.append(f"自動配種:{tag} 生產藥({NAME[g]})沒餵成(第 {p['pill_fail']} 次,下次再試){cost}")
            if p["pill_fail"] % FAIL_AI == 0:
                out.append(f"需要AI:{tag} 餵生產藥連續失敗 {p['pill_fail']} 次(看 captures\\pill_ask.png,pill.py)")
            pz.C.goto_tab("plaza")
    return out

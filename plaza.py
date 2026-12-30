"""把成豬放進豬豬廣場(2026-12-12,配種由使用者自己做,AI 只負責把值得配種的【母豬】放進廣場)。
拖到卡車的「要去哪裡呢?」對話框有兩鈕:出貨 / 放到廣場。

用法(在遊戲資料夾):
    BLUE:   python plaza.py --no 55
    賺錢號: $env:MUMU_DEV='127.0.0.1:16416'; python plaza.py --no 55
    --probe   只拖到卡車、存對話框截圖(captures\\plaza_dialog.png)後關掉,不放進廣場
    --count   只看廣場分頁、OCR 讀「N/M 頭」並寫進 plaza_state.json
只放 ♀ 的成豬(♂ 一律拒絕)。結束代碼:0 = 成功;1 = 拒絕/失敗;2 = 畫面不對;3 = 廣場已滿(呼叫端改出貨)。
2026-12-15:廣場頭數改自動判定 —— 放進去後讀廣場分頁「N/M 頭」記到 plaza_state.json;
放不進去時,畫面有「滿/上限」字樣或廣場分頁讀到 N>=M → 回 3。--set-count 只剩手動覆寫用。
"""
import argparse, json, os, re, subprocess, sys, time
import cv2
if os.path.basename(getattr(sys.modules.get("__main__"), "__file__", "") or "").lower() == "routine.py":
    RT = sys.modules["__main__"]        # 從 routine.py 呼叫時共用同一份(模板、DRY 等全域變數)
else:
    import routine as RT
import clean as C

PLAZA_BTN = (580, 990)      # 2026-12-12 實測:「要去哪裡呢?」右鈕 豬豬廣場(左鈕 出貨 318,990)
# 2026-12-22:賺錢號也會自動放母豬進廣場 → 狀態檔、截圖兩帳號分開(兩邊巡場會同時跑,共用會互相蓋掉)
_SFX = "" if RT.IS_BLUE else "_money"
DIALOG_SHOT = os.path.join(RT.HERE, "captures", f"plaza_dialog{_SFX}.png")
AFTER_SHOT = os.path.join(RT.HERE, "captures", f"plaza_after{_SFX}.png")     # 按「豬豬廣場」後的畫面(OCR 找「滿」)
COUNT_SHOT = os.path.join(RT.HERE, "captures", f"plaza_count{_SFX}.png")     # 廣場分頁(OCR 讀 N/M 頭)
PLAZA_TAB, PEN_TAB = (560, 205), (335, 205)                         # 上方分頁:豬豬廣場 / 豬豬小屋(rank_info.py 同座標)
STATE = os.path.join(RT.HERE, f"plaza_state{_SFX}.json")
LAST = {}                   # 最近一次讀到的廣場頭數 {"count": N, "cap": M};routine.py 用


def ocr_lines(path):
    """ocr_boxes.ps1(Windows OCR)→ [(x, y, 去空白文字)];失敗回 []。"""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(RT.HERE, "ocr_boxes.ps1"), "-img", os.path.abspath(path)],
                           capture_output=True, timeout=60)
    except Exception:                       # noqa: BLE001
        return []
    out = []
    for ln in r.stdout.decode("utf-8", errors="replace").splitlines():
        m = re.match(r"(\d+),(\d+),\d+,\d+\t(.*)", ln)
        if m:
            out.append((int(m.group(1)), int(m.group(2)), re.sub(r"\s+", "", m.group(3))))
    return out


def count_in(path):
    """廣場分頁截圖底部的「擴張2 N/M 頭」→ (N, M);讀不到 None。"""
    for _, y, t in ocr_lines(path):
        if y > 1100 and (m := re.search(r"(\d+)/(\d+)頭", t)):
            return int(m.group(1)), int(m.group(2))
    return None


def save_count(n, cap):
    try:
        ps = json.load(open(STATE, encoding="utf-8-sig"))
    except (OSError, ValueError):
        ps = {}
    ps["count"], ps["cap"], ps["count_at"] = n, cap, time.strftime("%Y-%m-%d %H:%M")
    json.dump(ps, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    LAST.update(count=n, cap=cap)


def shipped():
    """從廣場出貨成功的豬 no。2026-12-24 no282:出貨後記憶體還留著一份「活著、在廣場」的舊資料 → 讀廣場時要略過。"""
    try:
        return set(json.load(open(STATE, encoding="utf-8-sig")).get("shipped", []))
    except (OSError, ValueError):
        return set()


def save_shipped(no):
    try:
        ps = json.load(open(STATE, encoding="utf-8-sig"))
    except (OSError, ValueError):
        ps = {}
    ps["shipped"] = (ps.get("shipped", []) + [no])[-60:]
    json.dump(ps, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def peek_count():
    """切到廣場分頁讀頭數、記下來,再回小屋。回 (N, M) 或 None。"""
    img = C.goto_tab("plaza")               # 2026-12-22:「租借的豬已經回來啦」等通知會先關掉
    if img is not None:
        C.imwrite(COUNT_SHOT, img)
    C.goto_tab("pen")
    if img is None:                         # 2026-12-22:沒切到廣場就別讀,會讀到小屋的「飼養頭數 N/M 頭」
        return None
    r = count_in(COUNT_SHOT)
    if r:
        save_count(*r)
    return r


def pigs_in():
    """切到廣場分頁,從記憶體讀廣場裡的豬 → [{"no","bType","sex","paired","rented"}];讀不到 → None。停在廣場分頁,呼叫端要回小屋。
    2026-12-22 實測:在廣場分頁時 pig_data 有廣場的豬(place=2)、isPair。公豬的 isRental=1 只是「接受租借」(預設就是),
    真的租過才有 rentaldate。"""
    if C.goto_tab("plaza") is None:
        return None
    time.sleep(1)
    import mumu_pig_state as M
    from mumu_poop import ensure_root, heap_regions
    p, gone = ensure_root(), shipped()
    return [dict(no=int(r["no"]), bType=int(r["bType"]), sex={"0": "♂", "1": "♀"}.get(r.get("sex"), "?"),
                 paired=r.get("isPair") == "1", rented=bool(r.get("rentaldate")),
                 used=r.get("bleedno") not in (None, "", "0"))        # 配過了(每頭只能配一次)
            for r in M.rows(p, heap_regions(p)).values()
            if r.get("place") == "2" and r.get("isAlive") in ("1", None) and int(r["no"]) not in gone]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no", type=int)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--count", action="store_true", help="讀廣場分頁的 N/M 頭並記下來")
    ap.add_argument("--set-count", type=int, help="手動覆寫廣場頭數(平常會自動判定,不用跑)")
    a = ap.parse_args()
    if a.set_count is not None:
        try:
            ps = json.load(open(STATE, encoding="utf-8-sig"))
        except (OSError, ValueError):
            ps = {}
        ps["count"], ps["fail"] = a.set_count, {}
        json.dump(ps, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("plaza count =", a.set_count)
        return 0
    if a.no is None and not a.count:
        ap.error("--no 必填")
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
    C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
    RT.TPL_YES = C.imread(os.path.join(C.TPL, "btn_yes.png"))
    RT.TPL_TRUCK = C.imread(os.path.join(C.TPL, "truck.png"))
    if not RT.to_pen():
        print("需要AI:不在乾淨的豬豬小屋畫面 → 看", RT.SHOT)
        return 2
    if a.count:
        r = peek_count()
        print(f"廣場 {r[0]}/{r[1]} 頭" if r else f"讀不到廣場頭數(看 {COUNT_SHOT})")
        return 0 if r else 1
    if a.no is None:
        ap.error("--no 必填")
    pen = RT.Pen()
    pigs, _ = pen.pigs()
    q = next((p for p in pigs if p.get("no") == a.no), None)
    if q is None:
        print(f"no{a.no} 不在小屋")
        return 1
    if q["sex"] != "♀":
        print(f"no{a.no} 是 {q['sex']},只放母豬")
        return 1
    if not q["shippable"]:
        print(f"no{a.no} 還沒長成")
        return 1
    return move(pen, q, a.probe)


def move(pen, q, probe=False):
    """把長成的 ♀ q 拖到卡車並按「豬豬廣場」。0 成功 / 1 失敗 / 2 畫面不對。routine.py 也呼叫這個。"""
    if not RT.wait_truck():
        print("卡車等不到")
        return 1
    for attempt in range(6):
        found = RT.locate(pen, q)       # 2026-12-23:每次拖之前確認這頭還在,不在就停,不從舊位置盲拖(會拖到別頭)
        if found is None:
            print(f"no{q['no']} 已經不在小屋 → 沒有拖")
            return 1
        try:
            RT.drag_to_truck(pen, found[0]["addr"], found[1], attempt)      # 2026-12-30:和出貨同一套,抓到的是不是這頭會核對
        except Exception as e:      # noqa: BLE001
            print(f"拖曳出錯:{e}")
        time.sleep(2)
        img = RT.shot()
        if RT.ship_dialog(img):     # 2026-12-16:只認「要去哪裡呢?」視窗,別的視窗關掉重拖
            if RT.on_truck(pen, found[0]["addr"]):
                break
            print(f"上車的不是 no{q['no']} → 按 X 放回去再抓")
            C.tap(*RT.DIALOG_X)
            time.sleep(1)
        RT.to_pen()
        time.sleep(1.5)
    else:
        print("拖了 6 次都沒出現對話框")
        return 1
    C.imwrite(DIALOG_SHOT, img)
    if probe:
        print("對話框已存", DIALOG_SHOT)
        return 0
    LAST.clear()
    C.tap(*PLAZA_BTN)
    time.sleep(2)
    C.imwrite(AFTER_SHOT, RT.shot())    # 廣場滿了的話這時會跳提示
    full = any(("滿" in t or "上限" in t) for _, _, t in ocr_lines(AFTER_SHOT))   # OCR 約 2~4 秒,順便等轉場
    time.sleep(2)
    ok_tpl = C.imread(os.path.join(C.TPL, "btn_ok.png"))
    img = None
    for _ in range(5):                  # 廣場教學視窗、「等待進貨的小豬進貨成功了」、廣場已滿 等 OK 通知(任何分頁都點)
        img = RT.shot()
        _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, ok_tpl, cv2.TM_CCOEFF_NORMED))
        if v < 0.8:
            break
        C.tap(loc[0] + ok_tpl.shape[1] // 2, loc[1] + ok_tpl.shape[0] // 2)
        time.sleep(1.5)
    seen = None
    # 2026-12-22 19:13:畫面還停在小屋,讀到「飼養頭數 7/7」記成廣場 7/7 → 要確定在廣場分頁才讀,不然改用 peek_count
    if img is not None and not full and C.tab_on(img, "plaza"):
        C.imwrite(COUNT_SHOT, img)
        seen = count_in(COUNT_SHOT)
    if not RT.to_pen():
        print("需要AI:放進廣場後回不到小屋 → 看", RT.SHOT)
        return 2
    time.sleep(2)
    pen = RT.Pen()
    if any(p.get("no") == q["no"] for p in pen.pigs()[0]) or pen.row(q["no"]):
        r = None if full else peek_count()      # 沒看到「滿」字 → 去廣場分頁確認頭數
        if full or (r and r[0] >= r[1]):
            if full and LAST.get("cap") is None:
                r = peek_count()                # 記下滿的頭數(給 hourly 判斷買廣場擴張)
            print(f"廣場已滿{f'({r[0]}/{r[1]})' if r else ''} → no{q['no']} 沒放進去(看 {AFTER_SHOT})")
            return 3
        # 2026-12-24:no282 其實 10:58 就進廣場了,只是小屋的記憶體還是舊的 → 被當成失敗,自動配種也不知道有牠
        there = not full and any(p["no"] == q["no"] for p in pigs_in() or [])
        if not RT.to_pen():
            print("需要AI:確認廣場後回不到小屋 → 看", RT.SHOT)
            return 2
        if there:
            print(f"放進豬豬廣場 {q['breed']['name']} no{q['no']} {q.get('sex', '♀')}(小屋資料較慢更新,已在廣場確認)")
            return 0
        print(f"no{q['no']} 還在小屋 → 沒放進去(看 {DIALOG_SHOT}、{AFTER_SHOT})")
        return 1
    if seen is None:
        seen = peek_count()
    elif seen:
        save_count(*seen)
    print(f"放進豬豬廣場 {q['breed']['name']} no{q['no']} {q.get('sex', '♀')}" + (f"(廣場 {seen[0]}/{seen[1]})" if seen else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())


"""買設備(2026-12-09 省 token):木屑地板 / 豬豬小屋擴張 / 空調機。hourly.py 的自動步驟會呼叫,也可以手動跑。
母豬用地板(2026-12-23):跟木屑地板同樣流程;hourly.py 在有母豬懷孕且到期時叫。
用法(遊戲資料夾):
    python equip.py [money] --item 木屑地板|擴張|空調機 [--keep N] [--dry]
空調機(2026-12-11):先看小屋畫面(templates\\equip\\aircon_pen.png)和記憶體物件 10025,都正常就結束、不開商店;
    有一個不對才開購買視窗,按鈕是「購買並…」才買(點數扣掉 --keep 後要夠),是「取消設置」→ 需要AI。
    --dry 一定會開購買視窗(測試用),不買。
流程:養殖中心 → 道具設備 → 往上滑 → 點品項 → 用樣板確認購買視窗的品名(templates\\equip\\<品項>.png)
     和「購買並…」按鈕(btn_buy.png)都對了才按 → OK → 關閉 → 回豬豬小屋 → 用點數辨識確認扣了正確金額。
- 木屑地板還有效時按鈕是「取消設置」(btn_cancel.png):絕不點,只回報「仍有效」。
- 品名/按鈕對不上、點數沒照價格減少 → 印「需要AI:」並存截圖 captures\\equip_*.png。
- 成功後更新狀態檔:木屑地板到期 = 現在 + 7 天;擴張 → 小屋上限 +1。
- 旁邊的點數儲值 (450,875) 是真錢,這裡永遠不會點那一帶。
結束代碼:0 = 買到 / 仍有效;1 = 需要AI。
"""
import argparse, datetime, os, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("who", nargs="?", default="blue")
ap.add_argument("--item", choices=["木屑地板", "擴張", "空調機", "廣場擴張", "掃除機", "母豬用地板"], required=True)
ap.add_argument("--keep", type=int, default=0, help="空調機:買完至少要保留的點數")
ap.add_argument("--dry", action="store_true", help="打開購買視窗確認後就關掉,不買")
a = ap.parse_args()
MONEY = a.who.lower() == "money"
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
sys.stdout.reconfigure(encoding="utf-8")

import json                              # noqa: E402
import cv2                               # noqa: E402
import clean as C                        # noqa: E402
import mumu_poop                         # noqa: E402
import pt_ocr                            # noqa: E402
import soft_retry                        # noqa: E402

LOOK_AI = 3                              # 小屋沒看到、商店卻說已設置:連續幾次才交給 AI(soft_retry:隔超過 4 小時重算)

HERE = C.HERE
STATE = os.path.join(HERE, "money_state.json" if MONEY else "farm_state.json")
SHOT = os.path.join(HERE, "captures", "equip_money.png" if MONEY else "equip_ai.png")
TDIR = os.path.join(C.TPL, "equip")
TILE = {"木屑地板": (618, 590), "擴張": (280, 1220)}          # 往上滑之後的位置
EXP_PRICE = {4: 10000, 5: 30000, 6: 50000}                    # 目前上限 → 下一級擴張價格(②③④)
PLAZA_PRICE = {4: 10000}                                      # 目前廣場上限 → 下一級廣場擴張價格(②;③要場主 5 級,不自動買)
PLAZA_TAB, PLAZA_TILE = (340, 470), (618, 1050)               # 道具設備的「豬豬廣場」分頁;第一格之下的右邊品項,不用滑
FLOOR_PRICE = 5000
SOW_TILE = (280, 1050)                                        # 母豬用地板(2026-12-23):豬豬廣場分頁左下,5000pt、一週
AIRCON_PRICE = 2000
AIRCON_TILE = (618, 1050)                                     # 不用滑就看得到
SWEEPER_PRICE = 1000                                          # 便便掃除機(2026-12-14);壞了要換新的
SWEEPER_TILES = ((280, 1050), (280, 700))                     # 品項「便便掃除機」→ 展開 4 種掃除機 → 第一個(便便掃除機)
BUY_BTN, OK_BTN, DLG_X, PANEL_X = (450, 1185), (450, 1005), (740, 578), (745, 340)


def tpl(name):
    return C.imread(os.path.join(TDIR, name + ".png"))


def found(img, t, region, thr=0.85):
    y0, y1, x0, x1 = region
    _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[y0:y1, x0:x1], t, cv2.TM_CCOEFF_NORMED))
    return v >= thr


def need_ai(msg, img=None):
    if img is not None:
        C.imwrite(SHOT, img)
    print(f"需要AI:{msg}(畫面 {SHOT})")


def back_to_pen():
    for xy, w in ((DLG_X, 1.5), (PANEL_X, 1.5), ((335, 205), 2.5)):
        img = C.screen()
        if xy == DLG_X and img is not None and not found(img, tpl("btn_buy"), (1100, 1260, 200, 700)) \
                and not found(img, tpl("btn_cancel"), (1100, 1260, 200, 700)):
            continue                     # 購買視窗已經關了
        C.tap(*xy)
        time.sleep(w)


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def aircon_look():
    """看小屋裡的空調 → (正常嗎, 說明)。畫面(右頁左下)和記憶體物件都在才算正常。"""
    img = C.screen()
    if img is not None and not C.pen_tab(img):
        C.tap(335, 205)
        time.sleep(2.5)
    try:
        C.set_view(False)
        node = mumu_poop.pen_node(mumu_poop.AIRCON_TAG)
    except Exception as e:               # noqa: BLE001  記憶體讀不到就只看畫面
        print(f"空調機:讀記憶體失敗({e})")
        node = None
    pic = False
    for _ in range(3):
        img = C.screen()
        if img is not None and C.pen_tab(img) and found(img, tpl("aircon_pen"), (1150, 1320, 40, 180)):
            pic = True
            break
        time.sleep(2)
    words = {True: "有", False: "沒有", None: "讀不到"}
    return pic and node is not False, f"畫面{words[pic]}、記憶體{words[node]}"


def sweeper_look():
    """小屋圖層有沒有掃除機節點(tag 198)→ (在嗎, 說明);讀不到(沒豬沒便便找不到圖層)回 (None, ...)。"""
    img = C.screen()
    if img is not None and not C.pen_tab(img):
        C.tap(335, 205)
        time.sleep(2.5)
    try:
        node = mumu_poop.pen_node(mumu_poop.SWEEPER_TAG)
    except Exception as e:               # noqa: BLE001
        return None, f"讀記憶體失敗({e})"
    return node, {True: "在", False: "不在", None: "找不到小屋圖層"}[node]


def main():
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    st = load_state()
    eq = st.setdefault("equipment", {})
    aircon = a.item in ("空調機", "掃除機")       # 這兩項:先檢查,壞了才買,按鈕是「取消設置」→ 需要AI
    sweeper = a.item == "掃除機"
    if sweeper:
        price = SWEEPER_PRICE
        node, seen = sweeper_look()
        print(f"掃除機檢查:節點{seen}")
        if node is None:                 # 讀不到就不亂買
            return 0
        if node and not a.dry:
            soft_retry.bump("look:掃除機", reset=True)
            return 0
    elif aircon:
        price = AIRCON_PRICE
        ok, seen = aircon_look()
        print(f"空調機檢查:{seen}")
        if ok and not a.dry:
            soft_retry.bump("look:空調機", reset=True)
            return 0
    elif a.item == "擴張":
        cap = int(eq.get("小屋上限") or 0)
        price = EXP_PRICE.get(cap)
        if not price:
            print(f"小屋上限 {cap}:沒有下一級擴張(或狀態檔沒記上限)")
            return 1
    elif a.item == "廣場擴張":
        pcap = int(eq.get("廣場上限") or 4)
        price = PLAZA_PRICE.get(pcap)
        if not price or MONEY:
            print(f"廣場上限 {pcap}:沒有下一級可自動買(或不是 BLUE)")
            return 1
    else:
        price = FLOOR_PRICE
    img = C.screen()
    pt0 = pt_ocr.read_pt(img)
    if pt0 is None:
        need_ai("讀不出點數,沒買", img)
        return 1
    if pt0 < price and not a.dry and not aircon:      # 空調:先開商店確認真的沒了,再看點數
        print(f"點數 {pt0} 不夠 {a.item}({price}),沒買")
        return 1
    for attempt in range(2):             # 2026-12-09 BLUE 第一次沒打開(剛停狩獵?)→ 回小屋再走一次
        if img is not None and not C.pen_tab(img):
            C.tap(335, 205)
            time.sleep(2.5)
        for xy, w in (((110, 205), 2.5), ((450, 705), 2.5)):   # 養殖中心 → 道具設備
            C.tap(*xy)
            time.sleep(w)
        if sweeper:
            C.tap(*SWEEPER_TILES[0])
            time.sleep(2)
            C.tap(*SWEEPER_TILES[1])
        elif aircon:
            C.tap(*AIRCON_TILE)
        elif a.item in ("廣場擴張", "母豬用地板"):
            C.tap(*PLAZA_TAB)
            time.sleep(2.5)
            C.tap(*(PLAZA_TILE if a.item == "廣場擴張" else SOW_TILE))
        else:
            C.adb("shell", "input", "swipe", "450", "1250", "450", "600", "500")
            time.sleep(2)
            C.tap(*TILE[a.item])
        time.sleep(2)
        img = C.screen()
        if img is not None and found(img, tpl(a.item), (600, 760, 380, 760)):
            break
        back_to_pen()
        img = C.screen()
    if img is None or not found(img, tpl(a.item), (600, 760, 380, 760)):
        need_ai(f"{a.item}:購買視窗的品名對不上,沒買", img)
        back_to_pen()
        return 1
    if found(img, tpl("btn_cancel"), (1100, 1260, 200, 700)):
        if aircon and not a.dry:
            # 2026-12-22:商店說「已設置」就是沒壞(壞了按鈕會變「購買並…」),5 次警報查下來都是誤報:
            # 空調被豬擋住、掃除機節點剛好讀不到。連續 LOOK_AI 次都這樣才請 AI 看。
            n = soft_retry.bump(f"look:{a.item}")
            if n >= LOOK_AI:
                need_ai(f"{a.item}:小屋看起來不正常,但商店顯示已設置,沒買(連續 {n} 次,看一下)", img)
            else:
                C.imwrite(SHOT, img)
                print(f"{a.item}:小屋沒看到,但商店顯示已設置 → 當作正常(第 {n} 次)")
            back_to_pen()
            return 1 if n >= LOOK_AI else 0
        print(f"{a.item} 仍有效(按鈕是「取消設置」),沒買")
        if a.item == "木屑地板" and not eq.get("木屑地板到期"):
            print("注意:狀態檔沒有 木屑地板到期,ETA 會不準 → AI 下次補")
        back_to_pen()
        return 0
    if not found(img, tpl("btn_buy"), (1100, 1260, 200, 700)):
        need_ai(f"{a.item}:看不到「購買並…」按鈕,沒買", img)
        back_to_pen()
        return 1
    if a.dry:
        print(f"[dry] {a.item} 購買視窗確認 OK({price}pt),沒買")
        back_to_pen()
        return 0
    if aircon and pt0 - a.keep < price:
        print(f"{a.item}待買:壞了,但點數 {pt0} 扣掉保留 {a.keep} 不夠 {price},沒買")
        back_to_pen()
        eq["便便掃除機" if sweeper else "空調機"] = False
        import hourly
        hourly.dump_state(STATE, st)
        return 0
    C.tap(*BUY_BTN)
    time.sleep(2.5)
    C.tap(*OK_BTN)
    time.sleep(2)
    back_to_pen()
    img = C.screen()
    pt1 = pt_ocr.read_pt(img)
    if pt1 is None or pt0 - pt1 != price:
        need_ai(f"{a.item}:按了購買,點數 {pt0} → {pt1}(應減 {price}),請確認有沒有買到", img)
        return 1
    now = datetime.datetime.now()
    if a.item == "木屑地板":
        eq["木屑地板到期"] = (now + datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    elif a.item == "母豬用地板":
        eq["母豬用地板到期"] = (now + datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    elif sweeper:
        eq["便便掃除機"] = True
    elif aircon:
        eq["空調機"] = True
    elif a.item == "廣場擴張":
        eq["廣場上限"] = int(eq.get("廣場上限") or 4) + 2     # ②:4 → 6
        try:                                                   # 留種上限跟著變(breed_keep.json)
            kp = os.path.join(HERE, "breed_keep.json")
            bk = json.load(open(kp, encoding="utf-8-sig"))
            bk["plaza_cap"] = eq["廣場上限"]
            json.dump(bk, open(kp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        except (OSError, ValueError):
            pass
    else:
        eq["小屋上限"] = int(eq.get("小屋上限") or 0) + 1
    if isinstance(eq.setdefault("其他", []), list):
        eq["其他"].append(f"{a.item} {now:%Y-%m-%d %H:%M} 自動購買({price}pt)")
    st["pt"] = pt1
    import hourly
    hourly.dump_state(STATE, st)
    print(f"買了 {a.item}({price}pt,點數 {pt0} → {pt1})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

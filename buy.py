"""進貨小豬(C級/B級/A級)的固定按鈕流程,接著自動跑 routine.py --no-ship 餵新豬(2026-12-09 省 token)。
用法(遊戲資料夾):
    BLUE:   python buy.py --grade C --n 2
    賺錢號: python buy.py money --grade C --n 3
每買一頭都用記憶體確認豬數 +1;沒增加 → 存截圖 captures\\buy_*.png,回小屋看畫面上的「飼養頭數」:
有多 1 = 其實買到了;跳出「豬豬小屋已滿」= 印「小屋已滿」停止(不叫醒 AI);其他才印「需要AI」並停止。
點數夠不夠、買幾頭由呼叫端決定(hourly.py 自動步驟給 --n);小屋滿了會自動停。
"""
import argparse, os, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("who", nargs="?", default="blue")
ap.add_argument("--grade", choices=["C", "B", "A"], default="C")
ap.add_argument("--n", type=int, default=1)
a = ap.parse_args()
MONEY = a.who.lower() == "money"
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
sys.stdout.reconfigure(encoding="utf-8")

import clean as C                      # noqa: E402  (讀 MUMU_DEV)
import mumu_pig_state as M             # noqa: E402
import pen_label as L                  # noqa: E402

HERE = C.HERE
GRADE_XY = {"C": (480, 885), "B": (480, 715), "A": (480, 545)}   # A級要場主 3 級,1000pt
SHOT = os.path.join(HERE, "captures", "buy_money.png" if MONEY else "buy_ai.png")


def count():
    return len(M.state()[0])


def pen_label():
    """乾淨的小屋畫面上的「飼養頭數」(N, 上限);不在小屋或讀不到 → None。"""
    img = C.screen()
    return L.label(img) if img is not None and C.pen_tab(img) and C.popup(img) is None else None


def back_to_pen():
    """關掉「小屋已滿」、進貨確認(只按 不好)、活動公告,回到小屋。成功回傳 True。"""
    for _ in range(8):
        img = C.screen()
        if img is None:
            return False
        if L.full_popup(img):
            C.tap(450, 895)                   # 「豬豬小屋已滿」的 OK
        elif C.popup(img) is not None:
            C.dismiss(img)
        elif not C.pen_tab(img):
            C.tap(335, 205)
        else:
            return True
        time.sleep(2)
    return False


def main():
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
    C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
    lab0 = pen_label()
    bought = 0
    for i in range(a.n):
        before = count()
        for xy, wait in (((110, 205), 2.5), ((450, 365), 2.5), (GRADE_XY[a.grade], 2.5),
                         ((318, 1050), 3.5), ((390, 1050), 4)):   # 養殖中心→進貨小豬→等級→好→結果「進貨」(390:單鈕/左鈕都點得到)
            C.tap(*xy)
            time.sleep(wait)
        after = before
        for k in range(4):
            after = count()
            if after > before:
                break
            if k == 1:
                C.tap(318, 1050)          # 備援:B級結果畫面的「進貨」在左邊(旁邊是 競拍)
            time.sleep(2)
        if after <= before:
            img = C.screen()
            if img is not None:
                C.imwrite(SHOT, img)
            # 2026-12-22:先分辨兩種不用叫醒 AI 的情況(12-21 兩次小屋已滿、12-20 公告蓋住畫面但其實買到了)
            full = L.full_popup(img)
            lab = pen_label() if back_to_pen() else None
            if full:
                print(f"小屋已滿:遊戲說沒有空位,沒扣點數(畫面 {lab[0]}/{lab[1]} 頭)" if lab else "小屋已滿:遊戲說沒有空位,沒扣點數")
                break
            if lab and lab0 and lab[0] == lab0[0] + bought + 1:
                bought += 1
                print(f"進貨 {a.grade}級 第 {i + 1} 頭 OK(記憶體沒讀到,畫面飼養頭數 {lab[0]}/{lab[1]})")
                continue
            print(f"需要AI:第 {i + 1} 頭沒買到(記憶體豬數沒增加,可能點數不足/小屋滿/畫面不同)→ 看 {SHOT}")
            break
        bought += 1
        print(f"進貨 {a.grade}級 第 {i + 1} 頭 OK(小屋 {after} 頭)")
    print(f"共進貨 {bought} 頭({a.grade}級,{ {'C': 100, 'B': 500, 'A': 1000}[a.grade] * bought } pt)")
    if bought:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "routine.py", "--no-ship"], cwd=HERE, env=env, capture_output=True)
        print("--- routine.py --no-ship ---")
        print(r.stdout.decode("utf-8", "ignore").strip())
    return 0 if bought == a.n else 1


if __name__ == "__main__":
    sys.exit(main())

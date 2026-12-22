"""出貨後讀小屋實際頭數(2026-12-12):出貨後「等待進貨的小豬」(配種生的)會自己加入小屋,
所以不能用「出貨前頭數 − 出貨數」推算空位。先等一下讓小豬進來、關掉 OK 通知,再讀記憶體。
印出「飼養頭數 N/M」(畫面上的數字,含放牧);讀不到才數記憶體,印「小屋 N 頭」「放牧場 N 頭」。
畫面不乾淨印「需要AI:…」並回傳 2。
用法:python pen_count.py [等待秒數,預設 20](賺錢號先設 MUMU_DEV)
"""
import os, sys, time
import routine as RT
import clean as C
import pen_label


def main():
    wait = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
    C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
    RT.TPL_YES = C.imread(os.path.join(C.TPL, "btn_yes.png"))
    RT.TPL_TRUCK = C.imread(os.path.join(C.TPL, "truck.png"))
    time.sleep(wait)
    if not RT.to_pen():
        print("需要AI:數小屋頭數時畫面不乾淨 → 看", RT.SHOT)
        return 2
    time.sleep(1.5)
    img = C.screen()
    lab = pen_label.label(img) if img is not None and C.pen_tab(img) else None
    if lab:                                 # 2026-12-22:遊戲自己寫的頭數最準(放牧中的也算在內),讀到就不用再數
        print(f"飼養頭數 {lab[0]}/{lab[1]}")
        return 0
    pigs, _ = RT.Pen().pigs()
    print(f"小屋 {len(pigs)} 頭")
    # 2026-12-13:放牧場的豬也占飼養頭數(記憶體一次只有一邊的豬),不管狀態檔有沒有記放牧場都數
    try:
        import pasture as R
        n = len(R.ranch_pigs())
        RT.to_pen()
        print(f"放牧場 {n} 頭")
    except RuntimeError as e:
        print("需要AI:數放牧場失敗:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())

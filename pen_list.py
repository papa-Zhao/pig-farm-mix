"""手動確認:目前小屋裡有哪些豬(2026-12-14 從 routine.py / mumu_pig_state.py 拆出的獨立小工具)。
只讀遊戲記憶體,預設不點任何東西、不出貨、不餵食、不動畫面。

用法(在遊戲資料夾):
    BLUE:   python pen_list.py
    BLUE: $env:MUMU_DEV='127.0.0.1:16384'; python pen_list.py
    賺錢號: $env:MUMU_DEV='127.0.0.1:16416'; python pen_list.py
    --to-pen   先確認/切回乾淨的小屋畫面再讀(會點畫面:關對話框、放牧場點牌子回小屋)
    --json     輸出 JSON

注意:記憶體一次只有「畫面上那一邊」的豬(小屋或放牧場),所以請讓遊戲停在小屋,或加 --to-pen。
"""
import json, sys
import mumu_pig_state as M
from mumu_mem import IS_BLUE


def to_pen():
    import os
    import clean as C
    import routine as RT
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
    C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
    C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))
    RT.TPL_YES = C.imread(os.path.join(C.TPL, "btn_yes.png"))
    RT.TPL_TRUCK = C.imread(os.path.join(C.TPL, "truck.png"))
    return RT.to_pen(), RT.SHOT


def main():
    a = sys.argv[1:]
    if "--to-pen" in a:
        ok, shot = to_pen()
        if not ok:
            print("畫面不是乾淨的小屋,請手動回到小屋再跑;最後截圖:", shot)
            return 2
    pigs, now, wood = M.state()
    if "--json" in a:
        print(json.dumps(pigs, ensure_ascii=False, indent=1, default=str))
        return 0
    floor = f"木屑地板(到 {wood[1]:%m-%d %H:%M})" if wood else "普通地板"
    print(f"{now:%m-%d %H:%M:%S} {'BLUE' if IS_BLUE else '賺錢號'} 小屋 {len(pigs)} 頭  {floor}")
    for q in sorted(pigs, key=lambda q: q.get("no", 10**9)):
        b = q.get("breed")
        name = "病豬" if q["sick"] else (b["name"] if b else (f"pNo{q['bType']}" if "bType" in q else f"圖{q['tex']}"))
        if "no" not in q:
            print(f"  ?    {name:<8} 位置({q['x']},{q['y']}) 對不到記憶體資料")
            continue
        stage = "病豬" if q["sick"] else ("可出貨" if q["shippable"] else ("成豬?" if q["grown"] else "小豬"))
        star = f"★{b['rare']}" if b else ""
        eta = f" 預計{b['grown_eta']}" if b and not q["shippable"] and not q["sick"] else ""
        feed = "" if not b else (" 可餵" if q["can_eat"] else f" {q['eat_in_min']}分後可餵")
        vac = "疫苗✓" if q["vaccinated"] else "疫苗✗"
        if q["vac_uncertain"]:
            vac = "疫苗?"
        print(f"  no{q['no']:<4}{q['sex']} {name:<8}{star:<3} {stage:<4} {vac} 進貨{q['arrival']}{eta}{feed}"
              f" 位置({q['x']},{q['y']}){' ⚠同圖多筆' if q['ambiguous'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

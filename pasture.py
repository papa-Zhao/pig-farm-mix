"""放牧場(2026-12-11 BLUE 購入後實測)。

用法(在遊戲資料夾;賺錢號先設 $env:MUMU_DEV='127.0.0.1:16416'):
    python pasture.py              # 列出放牧場和小屋的豬(放牧欄:需要 / 已放牧 / 不用)
    python pasture.py --auto       # 放牧完成或已長成的拉回小屋;需要放牧的小豬拉進放牧場
    python pasture.py --send 44    # 指定把 no44 拉進放牧場
    python pasture.py --back 44    # 指定把 no44 拉回小屋
routine.py 每次巡場會呼叫 cycle()(只在狀態檔 equipment.放牧場 = true 時)。

實測到的事:
- 小屋「右半頁」把豬拖到最右緣放開 → 進放牧場,畫面自己切到放牧場。左半頁拖到右緣只會捲回右半頁,要再拖一次。
- 放牧場把豬拖到最左緣放開 → 回小屋。兩邊的牌子可以點:小屋右下「放牧場」、放牧場左下「豬豬小屋」。
- 放牧場分頁標籤仍是「豬豬小屋」,記憶體只有目前畫面那一邊的豬。
- pig_data:place 0 = 小屋、1 = 放牧場;placeIn = 最後一次移動時間(UTC);isExer 推定 1 = 已放牧(面板「需要」時是 0)。
- 放牧中的豬仍算在小屋飼養頭數裡。
"""
import argparse, datetime as dt, json, os, sys, time
import cv2

import clean as C
import mumu_pig_state as M
import soft_retry
from mumu_mem import IS_BLUE

STATE = os.path.join(C.HERE, "farm_state.json" if IS_BLUE else "money_state.json")
MARKS = os.path.join(C.HERE, "pasture_ai.json" if IS_BLUE else "pasture_money.json")
SIGN_TO_RANCH, SIGN_TO_PEN = (760, 1220), (140, 1220)
RIGHT_EDGE, LEFT_EDGE = (892, 900), (8, 900)
LONG_H = 8              # 放牧這麼久還沒變「已放牧」→ 要人看一次(完成的判斷方式還沒親眼驗證過)
TPL_RANCH = None


def load_templates():
    global TPL_RANCH
    if TPL_RANCH is None:
        TPL_RANCH = C.imread(os.path.join(C.TPL, "sign_ranch.png"))
    if C.TPL_TAB is None:
        C.TPL_TAB = C.imread(os.path.join(C.TPL, "tab_pen.png"))
        C.TPL_NO = C.imread(os.path.join(C.TPL, "btn_no.png"))
        C.TPL_PANEL = C.imread(os.path.join(C.TPL, "panel_time.png"))


def owned():
    try:
        return bool(json.load(open(STATE, encoding="utf-8-sig"))["equipment"].get("放牧場"))
    except (OSError, ValueError, KeyError, AttributeError):
        return False


def in_ranch(img=None):
    load_templates()
    img = C.screen() if img is None else img
    if img is None or not C.pen_tab(img):
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(img[1160:1280, 0:300], TPL_RANCH, cv2.TM_CCOEFF_NORMED))[1] >= 0.85


def goto(ranch):
    """切到放牧場(True)或小屋(False)。失敗丟 RuntimeError。"""
    load_templates()
    for _ in range(4):
        img = C.screen()
        if img is None:
            break
        if C.popup(img) is not None:
            C.dismiss(img)
            continue
        if not C.pen_tab(img):
            C.tap(335, 205)
        elif in_ranch(img) == ranch:
            return
        elif ranch:
            C.set_view(False)
            C.tap(*SIGN_TO_RANCH)
        else:
            C.tap(*SIGN_TO_PEN)
        time.sleep(4.5)                # 2026-12-29:掃記憶體變快(4 秒 → 1 秒),豬出現的時間改在這裡等
    img = C.screen()
    if img is None or in_ranch(img) != ranch:
        raise RuntimeError("切不到" + ("放牧場" if ranch else "小屋"))


def pigs_here():
    return [q for q in M.state()[0] if "no" in q and q.get("breed")]


def ranch_pigs():
    goto(True)
    return pigs_here()


def pen_pigs():
    goto(False)
    return pigs_here()


def needs(q):
    """需要放牧而且還沒完成。"""
    import grow_weight
    if grow_weight.failing(q):                    # 2026-12-25:要養成新娘豬的婚禮豬不放牧
        return False
    return q["breed"]["exer"] and not q["exer_done"] and not q["shippable"] and not q["sick"]


def label(q):
    return "已放牧" if q["exer_done"] else ("需要放牧" if q["breed"]["exer"] else "不用放牧")


def name(q):
    return f"{q['breed']['name']} no{q['no']}"


def _sprite(no):
    return next((q for q in pigs_here() if q["no"] == no), None)


def _drag(x, y, dst):
    C.adb("shell", "input", "swipe", str(int(x)), str(int(y)), str(dst[0]), str(dst[1]), "1500")
    time.sleep(3)


def _scroll_to_right(q):
    """左半頁的豬:按住拖到右緣,小屋捲回右半頁後放開(豬留在小屋右緣附近)。"""
    def touch(act, x, y):
        C.adb("shell", "input", "motionevent", act, str(int(x)), str(int(y)))

    shift = C.set_view(True)
    p = C.mumu_poop.ensure_root()
    layer = C.mumu_poop.pen_layer(p)
    q = _sprite(q["no"]) or q
    x, y, edge = q["x"] + shift, q["y"], (888, 800)
    if layer is None or not 0 <= x <= 900:
        return
    touch("DOWN", x, y)
    time.sleep(0.3)
    for i in range(1, 7):
        touch("MOVE", x + (edge[0] - x) * i / 6, y + (edge[1] - y) * i / 6)
    t0 = time.time()
    while time.time() - t0 < 8 and abs(C.shift_now(p, layer)) >= 3:
        touch("MOVE", edge[0] - 4, edge[1])
        touch("MOVE", *edge)
    time.sleep(0.5)
    touch("UP", *edge)
    time.sleep(2)


def send(no):
    """小屋 → 放牧場。成功回傳 True。拖到別頭(重疊)時把別頭拉回來。"""
    for _ in range(3):
        goto(False)
        before = {q["no"] for q in pigs_here()}
        q = _sprite(no)
        if q is None:
            return any(r["no"] == no for r in ranch_pigs())
        if q["x"] < C.EDGE:
            _scroll_to_right(q)
        C.set_view(False)
        if not in_ranch():
            q = _sprite(no)
            if q is None or q["x"] < C.EDGE:
                continue
            _drag(min(q["x"], 870), q["y"], RIGHT_EDGE)
        there = {r["no"] for r in ranch_pigs()}
        for other in (there & before) - {no}:
            recall(other)
        if no in there:
            goto(False)
            return True
    goto(False)
    return False


def recall(no):
    """放牧場 → 小屋。成功回傳 True。"""
    for _ in range(3):
        goto(True)
        q = _sprite(no)
        if q is None:
            break
        _drag(max(30, min(870, q["x"])), q["y"], LEFT_EDGE)
    else:
        goto(True)
        if _sprite(no) is not None:
            goto(False)
            return False
    goto(False)
    return True


def _hours(q):
    t = M.local(q.get("placeIn"))
    return (dt.datetime.now().astimezone() - t).total_seconds() / 3600 if t else 0


def _warn_once(q):
    """同一頭放牧很久還沒完成,只提醒一次。"""
    try:
        d = json.load(open(MARKS, encoding="utf-8"))
    except (OSError, ValueError):
        d = []
    if q["no"] in d:
        return False
    json.dump((d + [q["no"]])[-50:], open(MARKS, "w", encoding="utf-8"))
    return True


SOFT_AI = 2             # 同一頭放牧/拉回連續失敗幾輪才交給 AI(2026-12-15)


def _soft(say, ai, key, msg):
    n = soft_retry.bump(key)
    if n >= SOFT_AI:
        ai(f"{msg}(連續 {n} 輪)")
    else:
        say(f"放牧延後 {msg}(第 {n} 次,下次自動巡場再試)")


def cycle(say=print, ai=print, feed=None, dry=False):
    """一次完整的放牧巡視,結束時停在小屋。回傳放牧場裡剩下的豬。feed(pigs) = 在目前畫面餵這些豬(routine 提供)。"""
    try:
        for q in ranch_pigs():
            if not (q["exer_done"] or q["shippable"] or q["sick"]):
                continue
            why = "已放牧" if q["exer_done"] else ("已長成" if q["shippable"] else "生病")
            if dry:
                say(f"[dry] 拉回小屋 {name(q)}({why})")
            elif recall(q["no"]):
                soft_retry.bump(f"recall:{q['no']}", reset=True)
                say(f"拉回小屋 {name(q)}({why},放牧 {_hours(q):.1f} 小時)")
            else:
                _soft(say, ai, f"recall:{q['no']}", f"{name(q)} {why},但拖不回小屋")
        for q in [q for q in pen_pigs() if needs(q)]:
            if dry:
                say(f"[dry] 放牧 {name(q)}")
            elif send(q["no"]):
                soft_retry.bump(f"send:{q['no']}", reset=True)
                say(f"放牧 {name(q)}")
            else:
                # 2026-12-15:no106 自動拖 3 次失敗,AI 手動一次就進去 → 先等下一輪重試
                _soft(say, ai, f"send:{q['no']}", f"{name(q)} 需要放牧,但拖了 3 次進不了放牧場")
        left = ranch_pigs()
        if feed and left:
            feed(left)                         # 2026-12-22:整批交給 routine 決定順序(會搶吃的先餵)
            left = ranch_pigs()
        for q in left:
            if needs(q) and _hours(q) >= LONG_H and not dry and _warn_once(q):
                ai(f"{name(q)} 放牧 {_hours(q):.0f} 小時記憶體仍是 isExer={q['exer_raw']} → 開面板看「放牧」欄,"
                   "已完成就修 pasture.py 的判斷")
        return left
    finally:
        goto(False)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--send", type=int)
    ap.add_argument("--back", type=int)
    a = ap.parse_args()
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    load_templates()
    if a.send is not None:
        print("已進放牧場" if send(a.send) else "失敗")
    if a.back is not None:
        print("已回小屋" if recall(a.back) else "失敗")
    if a.auto:
        cycle()
    for title, pigs in (("放牧場", ranch_pigs()), ("小屋", pen_pigs())):
        print(f"{title} {len(pigs)} 頭")
        for q in sorted(pigs, key=lambda q: q["no"]):
            extra = f" 已 {_hours(q):.1f} 小時" if title == "放牧場" else ""
            print(f"  no{q['no']} {q['breed']['name']} {label(q)}(isExer={q['exer_raw']}){extra}"
                  f" {'【可出貨】' if q['shippable'] else '預計' + q['breed']['grown_eta']}")


if __name__ == "__main__":
    main()

r"""拍賣詳情頁 → 顯示這隻小豬的品種(BLUE,MuMu 127.0.0.1:16384,只讀記憶體 + 截圖)

用法(先在遊戲裡打開某隻小豬的拍賣「詳情頁」,有【出品者】、體重那一頁):
    %LOCALAPPDATA%\Programs\Python312\python.exe auction_species.py [--account blue|money]
    (--account 預設 blue;money = 賺錢號 16416。加 --debug 看 OCR 原文與所有候選)

原理(2026-12-13 實測):
  1. 伺服器回傳的拍賣列表以文字形式留在記憶體,用 '&' 分段,每段格式
       編號,現價,體重,截止時間,出品者ID,稀有度,食物,放牧,貼圖,性別,出品者名,競標者名,競標者ID,出價次數,bType
     最後的 bType 就是品種 pNo(對上 pig_about.json:貼圖範圍、稀有度都吻合)。
  2. 畫面顯示的體重 = 記憶體裡的體重 + 22(例:呼嚕 1.1 → 23.1kg、洛伊 5 → 27.0kg)。
  3. 詳情頁是哪一筆:截圖用 Windows OCR 讀體重 + 現價(再用性別、名字當輔助),去對記憶體裡的紀錄。
"""
import json, os, re, subprocess, sys, tempfile, time
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# --account blue|money 要在 import mumu_mem 之前處理(mumu_mem 在 import 時讀環境變數 MUMU_DEV)。
# blue = 127.0.0.1:16384(預設)、money = 127.0.0.1:16416;也接受 --account=money。
ACCOUNTS = {"blue": "127.0.0.1:16384", "money": "127.0.0.1:16416"}


def _take_account_arg(argv):
    name = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--account" and i + 1 < len(argv):
            name = argv[i + 1]; del argv[i:i + 2]; continue
        if a.startswith("--account="):
            name = a.split("=", 1)[1]; del argv[i]; continue
        i += 1
    return name


_acct = _take_account_arg(sys.argv)
if _acct is not None:
    if _acct.lower() not in ACCOUNTS:
        sys.exit(f"--account 只能是 blue 或 money(收到 {_acct!r})")
    os.environ["MUMU_DEV"] = ACCOUNTS[_acct.lower()]
from mumu_mem import pid, read, ADB, DEV
from mumu_dev import heap_regions

ACCOUNT = "money" if DEV == ACCOUNTS["money"] else "blue" if DEV == ACCOUNTS["blue"] else DEV


def announce():
    """印出現在操作哪個帳號;對方的巡場 busy lock 還新鮮(30 分鐘內)就警告。"""
    lock = os.path.join(HERE, "busy_money.lock" if ACCOUNT == "money" else "busy.lock")
    msg = f"[帳號 {ACCOUNT}  {DEV}]"
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 30 * 60:
        msg += f"  ⚠ {os.path.basename(lock)} 還在(30 分鐘內):自動巡場可能正在用這個帳號的畫面,滑動/截圖可能互相干擾"
    print(msg)

WEIGHT_OFFSET = 22.0
DEBUG = "--debug" in sys.argv
FOOD = {"0": "不挑食", "1": "有點挑食", "2": "挑食"}
GRAZE = {"0": "不要放牧", "2": "需要放牧"}

REC_RE = re.compile(
    rb"(\d+),(\d+),(\d+(?:\.\d+)?),(20\d\d-\d\d-\d\d \d\d:\d\d:\d\d),(\d+),(\d),(\d),(\d),(7\d\d),(\d),"
    rb"([^,&]*),([^,&]*),(\d*),(\d+),(\d+)(?=&|[^\d]|$)")


def screenshot():
    r = subprocess.run([ADB, "-s", DEV, "exec-out", "screencap", "-p"], capture_output=True, timeout=30)
    img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        sys.exit("截圖失敗(MuMu 沒連上?)")
    return img


def ocr(img):
    tmp = os.path.join(tempfile.gettempdir(), "auction_ocr.png")
    cv2.imencode(".png", img)[1].tofile(tmp)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        os.path.join(HERE, "ocr_win.ps1"), "-img", tmp],
                       capture_output=True, timeout=60)
    return r.stdout.decode("utf-8", "ignore")


def fix_digits(s):
    return s.replace("l", "1").replace("I", "1").replace("|", "1").replace("O", "0").replace("o", "0")


def read_screen(img):
    """回傳 dict(weight, price, name, sex) ;讀不到的欄位為 None。"""
    text = ocr(img)
    if DEBUG:
        print("--- OCR ---\n" + text + "-----------")
    flat = re.sub(r"\s+", "", text)
    out = {"weight": None, "price": None, "name": None, "sex": None}
    m = re.search(r"([0-9lIO|]+)[.,]([0-9lIO|])\s*kg", re.sub(r"\s+", "", text))
    if m:
        out["weight"] = float(fix_digits(m.group(1)) + "." + fix_digits(m.group(2)))
    else:    # 備用:只放大體重那塊再讀一次
        crop = img[700:820, 200:420]
        t2 = re.sub(r"\s+", "", ocr(cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)))
        m = re.search(r"([0-9lIO|]+)[.,]([0-9lIO|])", t2)
        if m:
            out["weight"] = float(fix_digits(m.group(1)) + "." + fix_digits(m.group(2)))
    # 現價 = 最高競拍額那格(單獨一行 "500pt");「競拍上限 5500pt」不算
    for line in text.splitlines():
        l = re.sub(r"\s+", "", line)
        if re.fullmatch(r"[0-9lIO]+[pP][tT]", l):
            out["price"] = int(fix_digits(l[:-2]))
    for line in text.splitlines():
        m = re.search(r"出\s*品\s*者\s*[】\]]\s*(.+)", line)
        if m:
            out["name"] = re.sub(r"\s+", "", m.group(1))
            break
    # 性別徽章(左上圓形):藍 = ♂、紅 = ♀
    badge = img[380:460, 30:130].reshape(-1, 3).astype(int)
    b, r_ = badge[:, 0].mean(), badge[:, 2].mean()
    sat = badge.max(1) - badge.min(1)
    strong = badge[sat > 80]
    if len(strong) > 50:
        out["sex"] = "0" if strong[:, 0].mean() > strong[:, 2].mean() else "1"
    return out


def memory_records():
    p = pid()
    recs = {}
    for s, e in heap_regions(p):
        d = read(p, s, e - s)
        if b"&" not in d:
            continue
        for m in REC_RE.finditer(d):
            g = [x.decode("utf-8", "replace") for x in m.groups()]
            # 第 7 欄(flag7)用途不明(多為 0);第 8 欄才是食物:0 不挑食、1 有點挑食、2 挑食(謝芳fun豬豬畫面「挑食」= 2 驗證)
            no, price, weight, limit, owner, rare, flag7, food, piglet, sex, oname, bname, bid, cnt, btype = g
            graze = flag7
            recs[(owner, limit, price, weight)] = dict(
                no=no, price=int(price), weight=float(weight), limit=limit, owner=owner, rare=int(rare),
                food=food, graze=graze, piglet=int(piglet), sex=sex, oname=oname, bidname=bname, bid=bid,
                bidcount=int(cnt), bType=int(btype))
    return list(recs.values())


def overlap(a, b):
    sa, sb = set(a or ""), set(b or "")
    return len(sa & sb) / max(1, len(sa | sb))


def main():
    about = {r[0]: r for r in json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8"))["pigs"]}
    announce()
    img = screenshot()
    scr = read_screen(img)
    print(f"畫面讀到:體重 {scr['weight']} kg  現價 {scr['price']} pt  性別 {'♂' if scr['sex']=='0' else '♀' if scr['sex']=='1' else '?'}  出品者 {scr['name']}")
    if scr["weight"] is None:
        sys.exit("讀不到體重 — 請先打開某隻小豬的拍賣詳情頁(有【出品者】那一頁)")
    recs = memory_records()
    print(f"記憶體裡的拍賣紀錄:{len(recs)} 筆")
    cand = [r for r in recs if abs(r["weight"] + WEIGHT_OFFSET - scr["weight"]) < 0.06]
    if scr["price"] is not None:
        c2 = [r for r in cand if r["price"] == scr["price"]]
        cand = c2 or cand
    if scr["sex"] is not None:
        c2 = [r for r in cand if r["sex"] == scr["sex"]]
        cand = c2 or cand
    if len(cand) > 1:
        cand.sort(key=lambda r: -overlap(r["oname"], scr["name"]))
    if DEBUG:
        for r in cand:
            print("候選", r)
    if not cand:
        print("對不到:記憶體裡沒有這筆(可能列表剛換頁/重新搜尋過,先回列表再點進這隻,或按「尋找」重新載入後再執行)")
        return
    best = cand[0]
    sp = about.get(best["bType"])
    amb = len(cand) > 1 and overlap(cand[1]["oname"], scr["name"]) >= overlap(best["oname"], scr["name"])
    print("=" * 40)
    if sp:
        # pig_about cols: pNo,name,rare,eatable,eat_times,eatable_time,isExer,lifespan,no_young,list,price,rank,color,special
        print(f"品種:#{sp[0]} {sp[1]}  ★{sp[2]}  {sp[12]}  成豬 {sp[7]}h  {'需放牧' if str(sp[6]) == '1' else '不用放牧'}")
    else:
        print(f"品種編號 pNo {best['bType']}(不在 pig_about.json 的圖鑑 1-6 卷內,到 pigfarmmix.net 查)")
    print(f"出品者 {best['oname']}  {best['weight'] + WEIGHT_OFFSET:.1f}kg  現價 {best['price']}pt  "
          f"{'♂' if best['sex']=='0' else '♀'}  ★{best['rare']}  {FOOD.get(best['food'], best['food'])}  貼圖 {best['piglet']}")
    if amb:
        print("(注意:有多筆體重/價格相同的候選,已用出品者名字排序;加 --debug 看全部)")
        for r in cand[1:4]:
            s2 = about.get(r["bType"])
            print(f"  另一候選:{r['oname']} → #{r['bType']} {s2[1] if s2 else '?'}")


if __name__ == "__main__":
    main()

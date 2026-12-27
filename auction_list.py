r"""拍賣列表 → 一次印出記憶體裡所有還在拍賣的小豬:品種、星數、性別、體重、現價、出品者(BLUE,MuMu 16384,只讀記憶體)

用法(在遊戲裡按「尋找」載入列表後,馬上執行;捲動列表會多載入的話也要捲完再跑):
    %LOCALAPPDATA%\Programs\Python312\python.exe auction_list.py [--account blue|money]
    選項: --account 帳號,blue(預設,16384)或 money(賺錢號,16416)
          --all     連已過期/舊列表的殘留紀錄也印
          --rare N   只印 ★N 以上
          --name 字  只印品種名或出品者含這個字的
          --sort price|weight|rare|time|pig   排序(預設 time = 快結束的在前)
資料來源與格式見 auction_species.py(伺服器列表字串,每段最後的數字是 bType);列表字串是暫存,隔一陣子/關掉詳情頁後可能被覆蓋。
"""
import argparse, datetime as dt, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from auction_species import memory_records, WEIGHT_OFFSET, FOOD, GRAZE, announce   # import 時已處理 --account 並從 argv 拿掉
from auction_weight import ends_at, key as auction_key     # key = 出品者 ID + 編號;編號 no 不同賣家會重複,不能單獨用


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--rare", type=int, default=0)
    ap.add_argument("--name", default="")
    ap.add_argument("--sort", default="time", choices=["price", "weight", "rare", "time", "pig"])
    ap.add_argument("--scroll", action="store_true",
                    help="自動往下捲列表(adb 滑動),每捲一次掃一次記憶體並合併各頁;連續 6 次沒有新紀錄就停")
    ap.add_argument("--max-rounds", type=int, default=80)
    ap.add_argument("--watch", type=float, nargs="?", const=2.0, default=None, metavar="秒",
                    help="手動捲動用:每隔幾秒(預設 2)只讀記憶體、合併新出現的紀錄,不碰畫面;按 Ctrl+C 結束並印出結果")
    a = ap.parse_args()
    announce()

    about = {r[0]: r for r in json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8"))["pigs"]}

    def dedupe(rs, seen=None):
        """同一筆拍賣(出品者 + 編號)只留一份;出價次數只會增加,所以留 bidcount 最大的(最新)。回傳新增/更新筆數。"""
        seen = {} if seen is None else seen
        n = 0
        for r in rs:
            old = seen.get(auction_key(r))
            if old is None or r["bidcount"] > old["bidcount"] or (r["bidcount"] == old["bidcount"] and r["price"] > old["price"]):
                n += old is None or r["bidcount"] > old["bidcount"]
                seen[auction_key(r)] = r
        return seen, n

    if a.watch is not None:
        import time
        seen = {}
        print(f"監看中(每 {a.watch:g} 秒讀一次記憶體,不碰畫面)。請在遊戲裡手動捲動列表,捲完按 Ctrl+C。")
        try:
            while True:
                seen, n = dedupe(memory_records(), seen)
                if n:
                    print(f"{time.strftime('%H:%M:%S')}  新增/更新 {n} 筆(累計 {len(seen)})", flush=True)
                time.sleep(a.watch)
        except KeyboardInterrupt:
            print()
        recs = list(seen.values())
    elif a.scroll:
        import subprocess, time
        from mumu_mem import ADB, DEV
        seen = {}
        def merge():
            n = 0
            for r in memory_records():
                k = (r["owner"], r["limit"], r["price"], r["weight"])
                if k not in seen:
                    seen[k] = r; n += 1
            return n
        print(f"先掃一次:新增 {merge()} 筆")
        # idle = 0
        # for i in range(a.max_rounds):
        #     subprocess.run([ADB, "-s", DEV, "shell", "input", "swipe", "450", "1100", "450", "500", "300"], capture_output=True)
        #     time.sleep(1.8)
        #     n = merge()
        #     print(f"捲第 {i + 1} 次:新增 {n} 筆(累計 {len(seen)})")
        #     idle = idle + 1 if n == 0 else 0
        #     if idle >= 6:      # 新的一頁約每 3 次捲動才載入一次,所以要連續 6 次都沒新紀錄才算到底
        #         break
        recs = list(seen.values())
    else:
        recs = list(dedupe(memory_records())[0].values())
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)

    def left(r):
        return (dt.datetime.strptime(r["limit"], "%Y-%m-%d %H:%M:%S") - now).total_seconds() / 3600

    total = len(recs)
    if not a.all:
        recs = [r for r in recs if -0.01 < left(r) <= 24.5]      # 還沒結束、且在 24 小時內(拍賣期限 24h)
        print(f"其中還沒結束的:{len(recs)} 筆(其餘是過期的殘留)")
    rows = []
    for r in recs:
        sp = about.get(r["bType"])
        name = sp[1] if sp else f"pNo{r['bType']}(圖鑑外)"
        color = sp[12] if sp else "?"
        if r["rare"] < a.rare:
            continue
        if a.name and a.name not in name and a.name not in r["oname"]:
            continue
        rows.append((r, name, color))
    key = {"price": lambda t: (t[0]["price"], left(t[0])), "weight": lambda t: t[0]["weight"],
           "rare": lambda t: (-t[0]["rare"], left(t[0])), "time": lambda t: left(t[0]),
           "pig": lambda t: (t[0]["bType"], left(t[0]))}[a.sort]
    rows.sort(key=key)

    print(f"記憶體裡的拍賣紀錄 {total} 筆;符合條件 {len(rows)} 筆"
          + ("" if a.all else "(只含還沒結束的;--all 看全部殘留)"))
    import unicodedata

    def pad(s, w):
        used = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)
        return s + " " * max(0, w - used)

    print(pad("品種", 16) + pad("★", 3) + pad("色", 6) + pad("性", 3) + pad("體重", 7) + pad("現價", 7) + pad("標", 3) + pad("截止", 16) + pad("剩餘", 8) + pad("食物", 9) + pad("放牧", 7) + "出品者")
    for r, name, color in rows:
        sp = about.get(r["bType"])
        graze = "?" if not sp else ("放牧" if str(sp[6]) == "1" else "-")     # 放牧需求取品種資料(pig_about.isExer)
        print(pad(name, 16) + pad(str(r["rare"]), 3) + pad(color, 6) + pad("♂" if r["sex"] == "0" else "♀", 3)
              + pad(f"{r['weight'] + WEIGHT_OFFSET:.1f}", 7) + pad(str(r["price"]), 7) + pad(str(r["bidcount"]), 3)
              + pad(f"{ends_at(r):%m/%d %H:%M:%S}", 16) + pad(f"{left(r):.1f}h", 8) + pad(FOOD.get(r["food"], r["food"]), 9) + pad(graze, 7) + r["oname"])
    if rows:
        from collections import Counter
        c = Counter(n for _, n, _ in rows)
        print("\n品種統計:" + "、".join(f"{n}×{k}" for n, k in c.most_common()))


if __name__ == "__main__":
    main()

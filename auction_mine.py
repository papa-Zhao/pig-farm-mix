r"""使用者自己的帳號在拍賣場「出品中」的小豬是什麼品種(遊戲畫面不顯示品種;2026-12-27)。只看不出價。

用法(遊戲資料夾):
    python auction_mine.py                                   列出找得到的(最近 3 小時上架的)
    python auction_mine.py --pigs "36.0 ★5 白 不挑食" "29.0 ★3 白"
                                                             照「出品中」畫面一隻寫一段,逐隻回答;查不到的就寫查不到
    選項: --within 3        最近幾小時內上架的。畫面寫「剩餘 20 小時」就要用 5 以上;最多 23
          --account money|blue   只用這台看(預設兩台都看)
          --wait 30         在巡場就等,最多等幾分鐘
  --pigs 每段的寫法:體重(必填)、星數(★5 或 5星)、顏色(白 灰 肉 米 粉)、食物(不挑食 / 有點挑食 / 挑食),用空白或逗號隔開,順序不拘。
  python = %LOCALAPPDATA%\Programs\Python312\python.exe
運作:
  使用者的帳號在手機上,這台電腦讀不到;所以用兩個 AI 帳號打開拍賣列表,從記憶體讀出品者和品種(auction_weight.py 的掃描)。
  認人:local_ids.json 的 my_owner(出品者 ID);還沒有就用 my_name(暱稱),對到 --pigs 的豬才把 ID 記下來(暱稱可能有人同名)。
查不到的原因:拍賣列表只列出「看的那個帳號圖鑑已收錄」的品種(2026-12-26 實測)→ 兩台都沒收錄的品種一定看不到。
  這時品種寫「查不到」,另外列出符合星數、顏色、不挑食,而且兩台都沒收錄的品種當「推測」。推測不是查到的。
  「不挑食」= 品種資料裡沒有指定食物(2026-12-27 比對 126 筆,全部吻合)。
結束代碼 0 = 至少一台看完,1 = 都沒看成。
"""
import argparse, json, os, re, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import auction_weight as W
import patrol_times

IDS = os.path.join(HERE, "local_ids.json")          # 只留本機,不進 git:my_name、my_owner
CODEX = {"blue": "codex_blue.json", "money": "codex_money.json"}
PIGLET = {"白": "716-719", "灰": "704-707", "肉": "700-703", "米": "708-711", "粉": "712-715"}     # 小豬圖檔 → 畫面上的顏色
FOODS = ("不挑食", "有點挑食", "挑食")                # 順序 = 紀錄裡的 0 / 1 / 2;「挑食」要最後比


def parse(s):
    """'36.0 ★5 白 不挑食' → dict(kg, rare, color, food)。沒寫的是 None。"""
    out = dict(text=s.strip(), kg=None, rare=None, color=None, food=None)
    for w in re.split(r"[\s,、,]+", s.strip()):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:kg)?", w, re.I)
        star = re.fullmatch(r"(?:★([1-6])|([1-6])[★星])", w)
        food = next((i for i, f in enumerate(FOODS) if w == f), None)
        if star:
            out["rare"] = int(star.group(1) or star.group(2))
        elif m:
            out["kg"] = float(m.group(1))
        elif food is not None:
            out["food"] = food
        elif w[:1] in PIGLET:
            out["color"] = w[0]
        elif w:
            sys.exit(f"--pigs 看不懂「{w}」(在「{s}」裡)")
    if out["kg"] is None:
        sys.exit(f"--pigs 每隻都要寫體重:「{s}」")
    return out


def species():
    """pNo → dict(name, rare, eatable, piglet, color),圖鑑 1-6 卷 + 活動豬。"""
    d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8-sig"))
    out = {r[0]: dict(name=r[1].replace("/", ""), rare=r[2], eatable=r[3], piglet=r[8], color=r[12]) for r in d["pigs"]}
    try:
        import event_pigs
        for r in event_pigs.rows():
            out.setdefault(r["pNo"], dict(name=r["name"], rare=r["rare"], eatable=r["eatable"], piglet=r["no_young"], color=r["color"]))
    except Exception as e:                          # noqa: BLE001  活動豬資料壞了還是要能回答
        print(f"活動豬名單讀不到:{e}")
    return out


def fits(x, sp):
    """這個品種的小豬會不會長成畫面上那樣。x:parse() 的結果或紀錄。"""
    if x["rare"] is not None and sp["rare"] != x["rare"]:
        return False
    if x["food"] is not None and (x["food"] == 0) != (not sp["eatable"]):
        return False
    if x["color"] is None:
        return True
    return sp["piglet"] == PIGLET[x["color"]] if sp["piglet"] else sp["color"][:1] == x["color"]


def same_pig(x, r, sp):
    """--pigs 寫的 x 是不是這筆拍賣 r。"""
    return (abs(r["kg"] - x["kg"]) < 0.06 and x["rare"] in (None, r["rare"]) and x["food"] in (None, int(r["food"]))
            and (x["color"] is None or sp is None or fits(dict(x, rare=None, food=None), sp)))


def look(todo, within, wait):
    """兩台同時看。回傳 {帳號: 結果}。巡場中就等(做法同 auction_weight.py)。"""
    got, end = {}, time.time() + wait * 60

    def one(who):
        acc = W.ACCOUNTS[who]
        path = os.path.join(HERE, acc["lock"])
        told = False
        while not patrol_times.clear(who, W.MARGIN) or not W.take_lock(path):
            if time.time() > end:
                print(f"{acc['name']} 一直在忙,這次沒看")
                return
            if not told:
                print(f"{acc['name']} 正在巡場或快要巡場,等它…", flush=True)
                told = True
            time.sleep(5)
        try:
            res, why = W.run_scan(who, within, newest=True)
        except subprocess.TimeoutExpired:
            res, why = None, "看太久,停掉了"
        finally:
            W.drop_lock(path)
        if res is None:
            print(f"{acc['name']} 沒看成:{why}")
            return
        got[who] = res
        print(f"{acc['name']}:看了 {len(res['records'])} 筆({res['sec']} 秒)"
              + ("" if res["complete"] else f";沒看完,只看到 {24 - res['reach_h']:.1f} 小時內上架的"), flush=True)

    threads = [threading.Thread(target=one, args=(w,)) for w in todo]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pigs", nargs="+", default=[])
    ap.add_argument("--within", type=float, default=3)
    ap.add_argument("--account", choices=list(W.ACCOUNTS))
    ap.add_argument("--wait", type=float, default=30)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    os.chdir(HERE)
    want = [parse(s) for s in a.pigs]
    ids = W.load(IDS)
    if not ids.get("my_owner") and not ids.get("my_name"):
        sys.exit("local_ids.json 沒有 my_name(使用者在遊戲裡的暱稱)")

    got = look([a.account] if a.account else list(W.ACCOUNTS), min(a.within, 23), a.wait)
    if not got:
        print("這次沒看成,不知道品種(不是查不到,晚點再跑一次)")
        return 1

    from auction_species import WEIGHT_OFFSET
    sps, mine = species(), {}
    for r in (r for res in got.values() for r in res["records"]):
        if r["owner"] == ids["my_owner"] if ids.get("my_owner") else r["oname"] == ids["my_name"]:
            k = (r["owner"], r["limit"], r["weight"])       # 編號 no 是每個賣家自己數的,會重複,不能單獨當鍵
            if k not in mine or r["bidcount"] > mine[k]["bidcount"]:
                mine[k] = dict(r, kg=round(r["weight"] + WEIGHT_OFFSET, 1))
    rest = sorted(mine.values(), key=lambda r: r["limit"], reverse=True)

    def line(r):
        sp = sps.get(r["bType"])
        return (f"{r['kg']:.1f}kg ★{r['rare']} {'♂' if r['sex'] == '0' else '♀'} {r['price']}pt({r['bidcount']} 標) {W.ends_at(r):%m/%d %H:%M:%S} 截止 → "
                + (f"{sp['name']}(#{r['bType']})" if sp else f"沒資料的品種 #{r['bType']}"))

    print()
    have = set()
    for who, res in got.items():
        if res["complete"]:                         # 沒看完的那台沒看到,不代表沒有 → 不拿來排除
            have |= {x["pNo"] for x in W.load(os.path.join(HERE, CODEX[who])).get("collected", [])}
    full = all(res["complete"] for res in got.values()) and (a.account is None and len(got) == len(W.ACCOUNTS))
    owners, missing = set(), 0
    for x in want:
        r = next((r for r in rest if same_pig(x, r, sps.get(r["bType"]))), None)
        if r:
            rest.remove(r)
            owners.add(r["owner"])
            print("✅ " + line(r))
            continue
        missing += 1
        print(f"❓ {x['text']} → 查不到")
        guess = [f"{sp['name']}(#{n})" for n, sp in sps.items() if n not in have and fits(x, sp)]
        if x["rare"] and x["color"] and len(guess) <= 6:
            print("     推測(沒有查到,只是條件符合、而且" + ("兩台都沒收錄" if full else "看完的那台沒收錄") + "的):" + ("、".join(guess) or "沒有符合的"))
    for r in rest:
        print(("➕ 畫面沒寫到的:" if want else "✅ ") + line(r))
    if missing:
        print("\n查不到的原因:拍賣列表只會列出看的那個帳號圖鑑已收錄的品種" + ("" if full else ";而且這次不是兩台都看完,可以再跑一次"))
    elif not want:
        print(f"\n共 {len(rest)} 隻。「出品中」比這個多的話,多的就是查不到(AI 帳號都沒收錄那個品種,或上架超過 {a.within:g} 小時)")
    if not ids.get("my_owner") and len(owners) == 1:
        ids["my_owner"] = owners.pop()
        with open(IDS, "w", encoding="utf-8") as f:
            json.dump(ids, f, ensure_ascii=False, indent=1)
        print("(已記下你的出品者 ID,之後不靠暱稱認)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

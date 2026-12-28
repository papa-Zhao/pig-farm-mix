"""圖鑑網站同步(2026-12-14):把兩個帳號遊戲內已收錄的品種補進圖鑑網站 artifact(slug ebf843c5-09f0-499a-8375-ce538c500d49)。
網站的資料 doc:BLUE = data/users/<site_user>/pig-farm-ai、賺錢號 = …/pig-farm-money(pig-farm = 使用者本人,絕不寫)。<site_user> 在 local_ids.json(只留本機,不進 git)。

  python codex_web_sync.py                 列出每個帳號「遊戲裡有、網站還沒記」的品種(用網站自己的名稱寫法)
  python codex_web_sync.py --done ai|money 名稱 …
                                           AI 寫進網站之後執行,記到 web_synced.json(本機鏡像,下次不再列)
  python codex_web_sync.py --seed ai|money 檔案.json
                                           用 db_get 讀到的 got 名單(JSON list、{"got":{...}},或 db_get as_file 存下的文字檔)重設鏡像
                                           (md = 重量獎章,一起重設)
                                           2026-12-24:日報每次先 db_get 兩個 doc 再 --seed,以網站實際內容為準(埃及豬鏡像標已同步、網站卻沒有,漏了好幾天)

  python codex_web_sync.py --done-medal ai|money
                                           把印出來的 WEB_MEDAL_* 寫進網站之後執行(2026-12-26 加,重量小章/大章,資料來自 codex_medal.py)
  python codex_web_sync.py --mine 檔案.txt  使用者本人的 doc(pig-farm,只讀)用 db_get as_file 存下來 → 算出他還沒登錄的品種、
                                           已經有小章/大章的品種,存 my_codex.json 給 auction_weight.py 用(2026-12-26 使用者要求每天自動更新)。
                                           整份 doc 也留一份在 logs\\my_codex\\日期.json(12-28):他勾的進度只存在網站上,資料壞了可以照著補回去

資料來源:BLUE = codex_blue.json(codex_scan.py)+ farm_state.json codex_img + codex_pending.json;賺錢號 = codex_money.json。
名稱:用 pNo 對到網站清單(圖鑑網站\\index.html 裡的 {"n":名稱,…,"no":pNo});對不到再用去掉 / ( ) 空白後的名稱比。
"""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.stdout.reconfigure(encoding="utf-8")
MIRROR = "web_synced.json"


def J(n, d):
    try:
        return json.load(open(os.path.join(HERE, n), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return d


SITE_USER = J("local_ids.json", {}).get("site_user", "<local_ids.json 沒有 site_user>")
DOCS = {"ai": f"data/users/{SITE_USER}/pig-farm-ai", "money": f"data/users/{SITE_USER}/pig-farm-money"}


def norm(s):
    return re.sub(r"[\s/()()]", "", s or "")


def site_names():
    """網站品種清單 → (pNo→名稱, 正規化名稱→名稱)。"""
    try:
        t = open(os.path.join(HERE, "圖鑑網站", "index.html"), encoding="utf-8").read()
    except OSError:
        return {}, {}
    by_no, by_norm = {}, {}
    for n, no in re.findall(r'\{"n":"([^"]+)"[^{}]*?"no":(\d+)\}', t):
        by_no.setdefault(int(no), n)
        by_norm.setdefault(norm(n), n)
    return by_no, by_norm


def collected(acct):
    """[(pNo 或 None, 遊戲/品種表名稱)]"""
    about = J("pig_about.json", {"cols": ["name"], "pigs": []})
    iN = about["cols"].index("name")
    pname = {r[0]: r[iN] for r in about["pigs"]}
    out = {}
    for x in J(f"codex_{'blue' if acct == 'ai' else 'money'}.json", {}).get("collected", []):
        if x.get("pNo") is not None:
            out[int(x["pNo"])] = x.get("name") or pname.get(int(x["pNo"]))
    if acct == "ai":
        for p in J("farm_state.json", {}).get("codex_img", []) + J("codex_pending.json", []):
            out.setdefault(int(p), pname.get(int(p)))
    try:                                    # 2026-12-23:新活動豬登上網站後,也勾這個帳號「已收集」
        import event_new
        out.update(event_new.collected(acct))
    except Exception as e:                  # noqa: BLE001
        print(f"新活動豬清單讀不到:{e}")
    return sorted(out.items())


def read_seed(path):
    """--seed 的檔案可以是:純 JSON、{"got":…}、db_get as_file 存下的檔({"…","data":{"got":…}} 一行,或前後夾說明文字)。找不到 got 就停,不寫鏡像。"""
    t = open(path, encoding="utf-8-sig").read()
    cands = []
    try:
        cands.append(json.loads(t))
    except ValueError:
        for i in (m.start() for m in re.finditer(r"\{", t)):
            try:
                cands.append(json.JSONDecoder().raw_decode(t[i:])[0])
                break
            except ValueError:
                continue
    for d in cands:
        if isinstance(d, dict) and isinstance(d.get("data"), dict):
            d = d["data"]
        if isinstance(d, list) or (isinstance(d, dict) and isinstance(d.get("got"), dict)):
            return d
    sys.exit(f"{path} 裡找不到 got 名單:這次不核對,先不要寫網站")


def mirror():
    return J(MIRROR, {"ai": [], "money": []})


def save_mirror(m):
    json.dump(m, open(os.path.join(HERE, MIRROR), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def site_key(no, name, by_no, by_norm):
    """這隻豬在網站上的名稱;對不到 → None。"""
    if name and norm(by_no.get(no)) != norm(name) and norm(name) in by_norm:
        return by_norm[norm(name)]
    return by_no.get(no)


def medal_todo(acct, by_no, by_norm, m):
    """遊戲有、網站還沒記的重量獎章 {網站名稱: [小章, 大章, 現在 ms]}(網站 md 的格式)。只加不減:獎章不會消失。"""
    have = {norm(k): v for k, v in m.get("md", {}).get(acct, {}).items()}
    names, out = dict(collected(acct)), {}
    for no, p in J(f"codex_medal_{'blue' if acct == 'ai' else 'money'}.json", {}).get("pigs", {}).items():
        key = site_key(int(no), names.get(int(no)), by_no, by_norm)
        s, l = (have.get(norm(key)) or [0, 0])[:2]
        if key and (p["s"] > s or p["l"] > l):
            out[key] = [p["s"] | s, p["l"] | l, int(time.time() * 1000)]
    return out


def todo(acct, by_no, by_norm, have):
    have_n = {norm(k) for k in have}
    miss, unknown = [], []
    for no, name in collected(acct):
        key = site_key(no, name, by_no, by_norm)
        if not key:
            unknown.append(f"#{no} {name}")
            continue
        if norm(key) not in have_n:
            miss.append(key)
    return miss, unknown


def stale(acct):
    """名單比場主資訊的圖鑑數少 → 提醒先重掃。2026-12-24 日報先列名單、之後才重掃,新掃到的 5 種漏勾。"""
    key, who = ("blue", "BLUE") if acct == "ai" else ("money", "賺錢號")
    have, real = J(f"codex_{key}.json", {}).get("total"), J("account_snapshot.json", {}).get(who, {}).get("codex")
    if have is not None and real and have < real:
        print(f"⚠ {who} 圖鑑名單還是舊的({have} 種,場主資訊 {real} 種)→ 先跑 python codex_scan.py {key},再跑一次 python codex_web_sync.py,不然會漏勾")
        return True
    return False


MINE_COPY = os.path.join("logs", "my_codex")
MINE, MINE_DROP = "my_codex.json", 5      # 登錄或獎章比上次少超過 5 種 = 讀錯檔或網站資料壞了,不覆蓋


def save_mine(path):
    """使用者在圖鑑網站勾的 → my_codex.json {"date", "have": 登錄幾種, "miss": [圖鑑 1-6 卷裡還沒登錄的 pNo],
    "s": [已有小章的 pNo], "l": [已有大章的 pNo]}(2026-12-28 加 s / l)。只寫本機。"""
    d = read_seed(path)
    got = d.get("got", d) if isinstance(d, dict) else d
    names = {norm(k) for k in got if not isinstance(got, dict) or got[k]}
    by_no, _ = site_names()
    about = J("pig_about.json", {"cols": ["name"], "pigs": []})
    iN = about["cols"].index("name")
    have = {r[0] for r in about["pigs"] if {norm(r[iN]), norm(by_no.get(r[0]))} & names}
    old = J(MINE, {})
    all_no = {r[0] for r in about["pigs"]}
    was = all_no - set(old["miss"]) if old.get("miss") else set()
    if not by_no or not have or len(have) < len(was) - MINE_DROP:
        print(f"⚠ 使用者名單看起來不對(讀到 {len(have)} 種,上次 {len(was)} 種),沒有更新 {MINE}")
        return 1
    # 獎章用網站清單的 pNo 對,不用豬名(武士豬有 #51 和 #161 5 星兩種,遊戲裡同名)
    md = d.get("md") or {} if isinstance(d, dict) else {}
    s, l = ([norm(k) for k, v in md.items() if v[i]] for i in (0, 1))
    small, large = (sorted(no for no, n in by_no.items() if norm(n) in x) for x in (s, l))
    before = len(old.get("s", [])) + len(old.get("l", []))
    if len(small) + len(large) < before - MINE_DROP:
        print(f"⚠ 使用者的獎章看起來不對(讀到 {len(small) + len(large)} 個,上次 {before} 個),沒有更新 {MINE}")
        return 1
    lost = sorted(set(s + l) - {norm(n) for n in by_no.values()})
    if lost:
        print(f"獎章對不到品種(當成沒有):{'、'.join(lost)}")
    os.makedirs(MINE_COPY, exist_ok=True)
    json.dump(d, open(os.path.join(MINE_COPY, time.strftime("%Y-%m-%d") + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"date": time.strftime("%Y-%m-%d"), "have": len(have), "miss": sorted(all_no - have), "s": small, "l": large},
              open(os.path.join(HERE, MINE), "w", encoding="utf-8"), ensure_ascii=False)
    title = {r[0]: r[iN] for r in about["pigs"]}
    new = [title[n] for n in sorted(have - was)] if was else []
    print(f"{MINE}:使用者已登錄 {len(have)} 種,沒登錄 {len(all_no - have)} 種;小章 {len(small)} 種、大章 {len(large)} 種" + (f";新登錄 {'、'.join(new)}" if new else ""))
    return 0


def main():
    a = sys.argv[1:]
    if a and a[0] == "--mine":
        return save_mine(a[1])
    m = mirror()
    if a and a[0] == "--done-medal":
        new = medal_todo(a[1], *site_names(), m)
        m.setdefault("md", {}).setdefault(a[1], {}).update(new)
        save_mirror(m)
        print(f"web_synced.json:{a[1]} 重量獎章記了 {len(new)} 種")
        return 0
    if a and a[0] in ("--done", "--seed"):
        acct = a[1]
        if acct not in DOCS:
            sys.exit("帳號要是 ai 或 money")
        if a[0] == "--done":
            m[acct] = sorted(set(m.get(acct, [])) | set(a[2:]))
        else:
            d = read_seed(a[2])
            m[acct] = sorted(d.get("got", d) if isinstance(d, dict) else d)
            if isinstance(d, dict):
                m.setdefault("md", {})[acct] = d.get("md") or {}
        save_mirror(m)
        print(f"web_synced.json:{acct} 現在記 {len(m[acct])} 種")
        by_no, by_norm = site_names()       # 2026-12-24:寫完再對一次,還有缺就當場印出來
        left = todo(acct, by_no, by_norm, m[acct])[0] if by_no else []
        if left:
            print(f"還沒寫完,再寫這些:WEB_TODO_{acct}={json.dumps(left, ensure_ascii=False)}")
        stale(acct)
        return 0
    by_no, by_norm = site_names()
    if not by_no:
        print("讀不到 圖鑑網站\\index.html 的品種清單,這次不同步")
        return 1
    total = 0
    for acct in ("ai", "money"):
        miss, unknown = todo(acct, by_no, by_norm, m.get(acct, []))
        total += len(miss)
        print(f"WEB_TODO_{acct}={json.dumps(miss, ensure_ascii=False)}  doc={DOCS[acct]}")
        if unknown:
            print(f"  網站清單對不到(不寫,報告裡提一下):{'、'.join(unknown)}")
        stale(acct)
        medal = medal_todo(acct, by_no, by_norm, m)
        total += len(medal)
        print(f"WEB_MEDAL_{acct}={json.dumps(medal, ensure_ascii=False)}")
    print("網站都是最新的,不用寫。" if not total else
          "→ 每個有缺的帳號:db_get 該 doc → 已有的(名稱去掉 / ( ) 後相同也算)略過 → db_write 加 got[名]=true、st[名]=[1, 現在 ms](ifVersion、shared_live public)→ codex_web_sync.py --done <帳號> 名稱…;"
          "WEB_MEDAL_* 不是空的 → 同一次 db_write 加 md={整個 WEB_MEDAL_*} → codex_web_sync.py --done-medal <帳號>")
    return 0


if __name__ == "__main__":
    sys.exit(main())

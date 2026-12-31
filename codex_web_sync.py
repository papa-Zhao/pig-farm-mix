r"""圖鑑網站的「已收集」和重量獎章(2026-12-14;2026-12-29 簡化):每天以網站上的實際內容為準,補上兩個帳號遊戲裡已經有的。

  python codex_web_sync.py <檔案> <檔案> <檔案>
      三個檔 = 圖鑑網站三份紀錄用 db_get as_file 存下來的(順序不拘,從檔案裡的 id 認):
        pig-farm-ai = BLUE、pig-farm-money = 賺錢號 → 缺的寫成 captures\site\ticks_*.json,印 SITE_TICKS(db_write_files 的 files,照抄;[] = 不用寫)
        pig-farm = 使用者本人,只讀 → 算出他還沒登錄的品種、已經有小章/大章的品種,存 my_codex.json 給 auction_weight.py 用(2026-12-26 使用者要求每天自動更新)。
                   整份也留一份在 logs\my_codex\日期.json(12-28):他勾的進度只存在網站上,資料壞了可以照著補回去
      寫完不用回報:明天會再讀一次網站,還缺的會再列。
      (2026-12-24:以前靠本機的紀錄判斷寫過沒,埃及豬記成已寫、網站卻沒有,漏了好幾天。)

不用 AI 的來源(2026-12-31 使用者要求):他在網站勾選時,網頁會另外存一份到他的 Neon 資料庫(專案 pig-farm-codex 的 codex_progress);
pull() 用唯讀帳號讀回來更新 my_codex.json,auction_weight.py 每次檢查都會叫。連線字串在 %USERPROFILE%\\.pigfarm\\neon_reader.txt(不進 git、不印出來)。

紀錄的路徑 = data/users/<site_user>/<id>,<site_user> 在 local_ids.json(只留本機,不進 git)。
資料來源:BLUE = codex_blue.json(codex_scan.py)+ farm_state.json codex_img + codex_pending.json;賺錢號 = codex_money.json;獎章 = codex_medal_*.json。
名稱:用 pNo 對到網站清單(圖鑑網站\index.html 裡的 {"n":名稱,…,"no":pNo});對不到再用去掉 / ( ) 空白後的名稱比。
"""
import json, os, re, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.stdout.reconfigure(encoding="utf-8")
OUT = os.path.join("captures", "site")


def J(n, d):
    try:
        return json.load(open(os.path.join(HERE, n), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return d


SITE_USER = J("local_ids.json", {}).get("site_user", "<local_ids.json 沒有 site_user>")
ACCT = {"pig-farm-ai": "ai", "pig-farm-money": "money"}      # pig-farm = 使用者本人,絕不寫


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


def read_doc(path):
    """db_get as_file 存下的檔 → (id, 版本, 內容);內容沒有 got 名單就停,什麼都不寫。"""
    for ln in open(path, encoding="utf-8-sig"):
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance((d.get("data") or {}).get("got"), dict):
            return d.get("id"), d.get("version"), d["data"]
    sys.exit(f"{path} 不是 db_get as_file 存下的紀錄(找不到 got 名單):先不要寫網站")


def site_key(no, name, by_no, by_norm):
    """這隻豬在網站上的名稱;對不到 → None。"""
    if name and norm(by_no.get(no)) != norm(name) and norm(name) in by_norm:
        return by_norm[norm(name)]
    return by_no.get(no)


def ticks(acct, doc, by_no, by_norm):
    """遊戲有、網站這份紀錄還沒有的 → ({"got":…, "st":…, "md":…}, [網站清單對不到的])。md = [小章, 大章, 現在 ms],只加不減:獎章不會消失。"""
    ms, have, out, odd = int(time.time() * 1000), {norm(k) for k, v in doc["got"].items() if v}, {}, []
    names = dict(collected(acct))
    for no, name in names.items():
        key = site_key(no, name, by_no, by_norm)
        if not key:
            odd.append(f"#{no} {name}")
        elif norm(key) not in have:
            out.setdefault("got", {})[key] = True
            out.setdefault("st", {})[key] = [1, ms]
    medals = {norm(k): v for k, v in (doc.get("md") or {}).items()}
    for no, p in J(f"codex_medal_{'blue' if acct == 'ai' else 'money'}.json", {}).get("pigs", {}).items():
        key = site_key(int(no), names.get(int(no)), by_no, by_norm)
        s, l = (medals.get(norm(key)) or [0, 0])[:2]
        if key and (p["s"] > s or p["l"] > l):
            out.setdefault("md", {})[key] = [p["s"] | s, p["l"] | l, ms]
    return out, odd


def stale(acct):
    """名單比場主資訊的圖鑑數少 → 提醒先重掃。2026-12-24 日報先列名單、之後才重掃,新掃到的 5 種漏勾。"""
    key, who = ("blue", "BLUE") if acct == "ai" else ("money", "賺錢號")
    have, real = J(f"codex_{key}.json", {}).get("total"), J("account_snapshot.json", {}).get(who, {}).get("codex")
    if have is not None and real and have < real:
        print(f"⚠ {who} 圖鑑名單還是舊的({have} 種,場主資訊 {real} 種)→ 先跑 python codex_scan.py {key},再跑一次,不然會漏勾")


READER = os.path.join(os.path.expanduser("~"), ".pigfarm", "neon_reader.txt")


def newest(d):
    """這份進度裡最後一次勾選的時間(ms)。"""
    return max([int(v[-1]) for k in ("st", "md") for v in (d.get(k) or {}).values() if isinstance(v, list) and v], default=0)


def pull():
    """從使用者的資料庫讀他最新的進度 → my_codex.json。回給 log 看的一行;讀不到就沿用原本的名單。"""
    try:
        url = open(READER, encoding="utf-8-sig").read().strip()
    except OSError:
        return "使用者名單:沒有資料庫的連線檔,沿用原本的"
    if not (m := re.fullmatch(r"postgresql://[^:/@\s]+:[^/@\s]+@([\w.-]+)/\w+", url)):
        return "使用者名單:資料庫的連線檔格式不對,沿用原本的"
    ask = urllib.request.Request(f"https://{m[1]}/sql", json.dumps(dict(query="SELECT data FROM codex_progress WHERE id = 'pig-farm'", params=[])).encode(),
                                 {"Neon-Connection-String": url, "Content-Type": "application/json"})
    why = ""
    for wait in (3, 0):                         # 資料庫平常在睡,第一次可能逾時
        try:
            with urllib.request.urlopen(ask, timeout=20) as r:
                rows = json.load(r)["rows"]
            break
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}"
        except Exception as e:                  # noqa: BLE001  只寫種類,不寫內容
            why = type(e).__name__
        time.sleep(wait)
    else:
        return f"使用者名單:資料庫讀不到({why}),沿用原本的"
    d = rows[0]["data"] if rows else None
    d = json.loads(d) if isinstance(d, str) else d
    if not isinstance(d, dict) or not isinstance(d.get("got"), dict):
        return "使用者名單:資料庫裡還沒有,沿用原本的"
    if newest(d) < J(MINE, {}).get("ms", 0):
        return "使用者名單:資料庫的比較舊,沿用原本的"
    save_mine(d)
    return "使用者名單:已從資料庫更新"


MINE_COPY = os.path.join("logs", "my_codex")
MINE, MINE_DROP = "my_codex.json", 5      # 登錄或獎章比上次少超過 5 種 = 讀錯檔或網站資料壞了,不覆蓋


def save_mine(d):
    """使用者在圖鑑網站勾的 → my_codex.json {"date", "have": 登錄幾種, "miss": [圖鑑 1-6 卷裡還沒登錄的 pNo],
    "s": [已有小章的 pNo], "l": [已有大章的 pNo]}(2026-12-28 加 s / l)。只寫本機。"""
    names = {norm(k) for k, v in d["got"].items() if v}
    by_no, _ = site_names()
    about = J("pig_about.json", {"cols": ["name"], "pigs": []})
    iN = about["cols"].index("name")
    have = {r[0] for r in about["pigs"] if {norm(r[iN]), norm(by_no.get(r[0]))} & names}
    old = J(MINE, {})
    all_no = {r[0] for r in about["pigs"]}
    was = all_no - set(old["miss"]) if old.get("miss") else set()
    if not by_no or not have or len(have) < len(was) - MINE_DROP:
        print(f"⚠ 使用者名單看起來不對(讀到 {len(have)} 種,上次 {len(was)} 種),沒有更新 {MINE}")
        return
    # 獎章用網站清單的 pNo 對,不用豬名(武士豬有 #51 和 #161 5 星兩種,遊戲裡同名)
    md = d.get("md") or {}
    s, l = ([norm(k) for k, v in md.items() if v[i]] for i in (0, 1))
    small, large = (sorted(no for no, n in by_no.items() if norm(n) in x) for x in (s, l))
    before = len(old.get("s", [])) + len(old.get("l", []))
    if len(small) + len(large) < before - MINE_DROP:
        print(f"⚠ 使用者的獎章看起來不對(讀到 {len(small) + len(large)} 個,上次 {before} 個),沒有更新 {MINE}")
        return
    lost = sorted(set(s + l) - {norm(n) for n in by_no.values()})
    if lost:
        print(f"獎章對不到品種(當成沒有):{'、'.join(lost)}")
    os.makedirs(MINE_COPY, exist_ok=True)
    json.dump(d, open(os.path.join(MINE_COPY, time.strftime("%Y-%m-%d") + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"date": time.strftime("%Y-%m-%d"), "have": len(have), "miss": sorted(all_no - have), "s": small, "l": large, "ms": newest(d)},
              open(os.path.join(HERE, MINE), "w", encoding="utf-8"), ensure_ascii=False)
    title = {r[0]: r[iN] for r in about["pigs"]}
    new = [title[n] for n in sorted(have - was)] if was else []
    print(f"{MINE}:使用者已登錄 {len(have)} 種,沒登錄 {len(all_no - have)} 種;小章 {len(small)} 種、大章 {len(large)} 種" + (f";新登錄 {'、'.join(new)}" if new else ""))


def main():
    docs = {i: (ver, d) for i, ver, d in map(read_doc, sys.argv[1:])}
    if not docs or not docs.keys() <= {*ACCT, "pig-farm"}:
        sys.exit(__doc__)
    by_no, by_norm = site_names()
    if not by_no:
        sys.exit("讀不到 圖鑑網站\\index.html 的品種清單,這次不同步")
    if "pig-farm" in docs:
        save_mine(docs["pig-farm"][1])
    files = []
    for i, acct in ACCT.items():
        if i not in docs:
            continue
        ver, doc = docs[i]
        out, odd = ticks(acct, doc, by_no, by_norm)
        who = "BLUE" if acct == "ai" else "賺錢號"
        print(f"{who}:網站記了 {len(doc['got'])} 種;要補 已收集 {'、'.join(out.get('got', {})) or '沒有'};獎章 {'、'.join(out.get('md', {})) or '沒有'}"
              + (f";網站清單對不到(不寫):{'、'.join(odd)}" if odd else ""))
        stale(acct)
        if out:
            os.makedirs(OUT, exist_ok=True)
            path = os.path.join(HERE, OUT, f"ticks_{acct}.json")
            json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False)
            files.append(dict(op="merge", path=f"data/users/{SITE_USER}/{i}", file_path=path, ifVersion=ver))
    print("SITE_TICKS=" + json.dumps(files, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

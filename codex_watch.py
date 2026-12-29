r"""還沒收錄圖鑑的豬:廣場裡有沒有、有沒有自己不見了(2026-12-25 使用者同意;只有 BLUE)。

起因(12-25):豬屍 no301 進廣場等對象,排序只看小屋 → 10 分鐘後又花一張券去抓豬屍;
  巴克夏豬 no292 不是巡場出貨的(下午就不在了),名單到晚上重掃才知道已收錄。
做法:
  1 save_plaza():codex_breed.py 每輪巡場收尾看完廣場 → plaza_now.json。
  2 plaza_species():廣場裡 BLUE 自己的豬 → hunt_plan.build、stock_plan.buy_options 當成「在養」,不再重複抓。
    借來的公豬也會出現在廣場 → 只認小屋養過的(farm_state 的 pigs)或巡場放進去的(plaza_state 的 log)。
  3 check():小屋裡還沒收錄的豬記進 codex_watch.json;之後小屋和廣場都沒有、也不是巡場出貨的 → 回傳,
    hourly.py 收尾放掉 lock 後呼叫 rescan() 跑 codex_scan.py(約 80 秒)。
    廣場這輪沒看到(plaza_now.json 不是剛寫的)就不判斷。
手動看:python codex_watch.py(只印現況,不碰遊戲)
"""
import datetime as dt, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
PLAZA_NOW, WATCH = (os.path.join(HERE, f) for f in ("plaza_now.json", "codex_watch.json"))
STALE_H = 6                     # plaza_now.json 超過幾小時就不當現況
FRESH_MIN = 15                  # check() 只用幾分鐘內寫的廣場資料(這輪巡場剛看的)
MAX_DAY = 3                     # 一天最多自動重掃幾次
MAX_TRY = 3                     # 同一頭重掃失敗幾次就不再試(等每天的例行掃描)


def _load(path, default):
    try:
        return json.load(open(os.path.join(HERE, path), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _save(path, x):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(x, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def unlisted(b, got=None):
    """圖鑑還沒收錄嗎(#1~#799)。名單讀不到(空的)→ False,照舊處理。"""
    if got is None:
        import breed_routes
        got = breed_routes.collected()
    return bool(got) and 1 <= int(b or 0) < 800 and int(b) not in got


def save_plaza(rows):
    """rows = {no: pig_data 列}(在廣場分頁讀的)→ 記下現在在廣場的豬;sex 只記還沒配過、能再配的。"""
    here = {str(n): r for n, r in rows.items() if r.get("place") == "2" and r.get("isAlive") in ("1", None) and r.get("bType")}
    _save(PLAZA_NOW, dict(at=time.strftime("%Y-%m-%d %H:%M"), pigs={n: int(r["bType"]) for n, r in here.items()},
                          sex={n: {"0": "♂", "1": "♀"}.get(r.get("sex")) for n, r in here.items()
                               if r.get("isPair") != "1" and r.get("bleedno") in (None, "", "0") and not r.get("rentaldate")}))


def _plaza(max_min):
    """plaza_now.json 夠新 → {no: bType};太舊、沒有 → None。"""
    d = _load(PLAZA_NOW, {})
    try:
        age = (dt.datetime.now() - dt.datetime.strptime(d["at"], "%Y-%m-%d %H:%M")).total_seconds() / 60
        return {int(n): int(b) for n, b in d["pigs"].items()} if -5 <= age <= max_min else None
    except (KeyError, ValueError, AttributeError, TypeError):
        return None


def plaza_species(account="blue"):
    """廣場裡 BLUE 自己的豬有哪些品種(借來的公豬不算)。讀不到、太舊 → 空集合。"""
    if account != "blue":
        return set()
    now, mine = _plaza(STALE_H * 60) or {}, own_pigs()
    return {b for n, b in now.items() if n in mine}


def plaza_herd():
    """廣場裡 BLUE 自己的、還能配種的豬 [(bType, 性別)](上次到廣場時記的)。"""
    now, sex, mine = _plaza(STALE_H * 60) or {}, _load(PLAZA_NOW, {}).get("sex", {}), own_pigs()
    return [(b, sex[str(n)]) for n, b in now.items() if n in mine and str(n) in sex]


def herd():
    """BLUE 自己養著、之後還能配種的豬 [(bType, "♀" / "♂" / None)]:小屋(hourly.py 每輪記的 pen_herd)+ 廣場。"""
    return [(int(b), s) for b, s in _load("farm_state.json", {}).get("pen_herd", [])] + plaza_herd()


def sows():
    """懷孕中、還沒接生的 ♀ 各自的目標 [[pNo…]](借公豬配新圖鑑的;雜種豬互配生什麼不一定,不算)。"""
    return [p["res"] for p in _load("codex_breed_state.json", {}).get("pigs", []) if p.get("sex") == "♀" and p.get("res") and not p.get("born")]


def own_pigs():
    """BLUE 自己的豬的 no(小屋養過的 + 巡場放進廣場的)。借來的公豬不在裡面。
    進小屋超過 3 天的會從 farm_state 搬到 farm_pigs_gone.jsonl(hourly.archive_pigs),也要算。"""
    mine = {int(p["no"]) for p in _load("farm_state.json", {}).get("pigs", []) if str(p.get("no") or "").isdigit()}
    mine |= {int(m.group(1)) for x in _load("plaza_state.json", {}).get("log", []) if (m := re.search(r" no(\d+)$", x))}
    try:
        with open(os.path.join(HERE, "farm_pigs_gone.jsonl"), encoding="utf-8") as f:
            mine |= {int(m.group(1)) for x in f if (m := re.search(r'"no": (\d+)', x))}
    except OSError:
        pass
    return mine


def own_pigs_money():
    """賺錢號自己的豬的 no。沒有逐頭名冊 → 小屋現有的(pen_watch)+ 離開小屋的(events.jsonl gone,2026-12-22 起)+ 巡場放進廣場的。"""
    mine = {int(n) for n in _load("money_state.json", {}).get("pen_watch") or {}}
    mine |= {int(m.group(1)) for x in _load("plaza_state_money.json", {}).get("log", []) if (m := re.search(r" no(\d+)$", x))}
    try:
        with open(os.path.join(HERE, "events.jsonl"), encoding="utf-8") as f:
            for x in f:
                if '"gone"' in x and '"money"' in x:
                    e = json.loads(x)
                    if e.get("kind") == "gone" and e.get("account") == "money" and e.get("no"):
                        mine.add(int(e["no"]))
    except (OSError, ValueError):
        pass
    return mine


def check(pen, got=None):
    """pen = {no: (名字, bType)}(這輪巡場開始時小屋和放牧場的豬)。→ 不見了、又還沒收錄的 [(no, 名字)]。"""
    plaza = _plaza(FRESH_MIN)
    if not pen or plaza is None:
        return []
    if got is None:
        import breed_routes
        got = breed_routes.collected()
    st = _load(WATCH, {})
    watch = {int(n): v for n, v in st.get("pigs", {}).items() if unlisted(v["bType"], got)}      # 收錄了就不用再看
    lost = [(n, v["name"]) for n, v in sorted(watch.items()) if n not in pen and n not in plaza]
    for n, (name, b) in pen.items():
        watch.pop(n, None)                      # 養失敗變成雜種豬的,品種會變 → 用現在的重記
        if unlisted(b, got):
            watch[n] = dict(name=name, bType=int(b))
    st["pigs"] = {str(n): v for n, v in sorted(watch.items())}
    _save(WATCH, st)
    return lost


def rescan(lost, run=None):
    """重掃圖鑑(呼叫端要先放掉 busy.lock,codex_scan.py 會自己上鎖)。→ 要寫進紀錄的一行;今天掃太多次 → None。"""
    import breed_routes
    st, today = _load(WATCH, {}), time.strftime("%Y-%m-%d")
    n = st.get("scans", 0) if st.get("date") == today else 0
    if n >= MAX_DAY:
        return None
    st.update(date=today, scans=n + 1)
    before, who = breed_routes.collected(), "、".join(f"{name} no{no}" for no, name in lost)
    code = (run or _scan)()
    pigs = st.get("pigs", {})
    for no, _ in lost:                          # 掃完就不用再看(還沒收錄 = 不是出貨);沒掃成 → 下一輪再試
        v = pigs.get(str(no))
        if v and code != 0:
            v["tries"] = v.get("tries", 0) + 1
        if v and (code == 0 or v["tries"] >= MAX_TRY):
            del pigs[str(no)]
    _save(WATCH, st)
    if code != 0:
        return f"{who} 不是巡場出貨就不見了,重掃圖鑑沒成功(代碼 {code})"
    names = {int(r[0]): r[1] for r in _load("pig_about.json", {}).get("pigs", [])}
    new = sorted(breed_routes.collected() - before)
    return f"{who} 不是巡場出貨就不見了,重掃圖鑑:" + ("新收錄 " + "、".join(names.get(x, f"#{x}") for x in new) if new else "沒有新收錄")


def _scan():
    lock = os.path.join(HERE, "busy.lock")
    try:
        r = subprocess.run([sys.executable, "codex_scan.py", "blue"], cwd=HERE, capture_output=True, timeout=300,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:           # 被中斷時 codex_scan 來不及刪自己的 lock
        try:
            if open(lock, encoding="utf-8").read() == "圖鑑掃描":
                os.remove(lock)
        except OSError:
            pass
        return "逾時"
    print(r.stdout.decode("utf-8", "ignore").strip()[-400:])
    return r.returncode


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("廣場裡算「在養」的品種:", sorted(plaza_species()))
    print("看著的未收錄豬:", json.dumps(_load(WATCH, {}), ensure_ascii=False))

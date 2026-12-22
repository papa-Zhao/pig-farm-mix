"""可調整的巡場策略 + 進出貨紀錄(2026-12-11)。

hourly.py 讀 strategy.json 決定進貨等級和保留點數,並把進出貨寫進 events.jsonl。
權限(使用者 2026-12-12 起):BLUE 由 AI 自己決定,可直接 set(要寫 --reason,並在報告說明);
賺錢號只能建議,set 要使用者在對話中同意那一項修改後才執行。不要手改 strategy.json。
現行設定見 strategy.json(賺錢號 A級;BLUE 的 buy_grade 自 2026-12-16 起不使用,由 stock_plan.py 每格自己排);下面 DEFAULTS 只是檔案缺少時的預設值。
    python strategy.py report [--days 7]
    python strategy.py set blue|money buy_grade C|B|A --reason "..."     (A 要場主 3 級)
    python strategy.py set blue|money reserve_pt 500..5000 --reason "..."
同一帳號同一欄位改完 3 天內不能再改(使用者直接下令時加 --user)。每次修改記在 strategy_log.jsonl。
"""
import argparse, collections, datetime, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {"blue": {"buy_grade": "B", "reserve_pt": 500},
            "money": {"buy_grade": "C", "reserve_pt": 500}}
GRADE_PRICE = {"C": 100, "B": 500, "A": 1000}
GRADE_LEVEL = {"A": 3}                      # 要場主幾級(狀態檔 owner_level)才能進
STATE = {"blue": "farm_state.json", "money": "money_state.json"}
RESERVE_RANGE = (500, 5000)
HOLD_DAYS = 3


def _path(name):
    return os.path.join(HERE, name)


def _json(name, default):
    try:
        with open(_path(name), encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _lines(name):
    out = []
    try:
        with open(_path(name), encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _append(name, rows):
    with open(_path(name), "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def unlocked(account, grade):
    level = _json(STATE[account], {}).get("owner_level") or 0
    return level >= GRADE_LEVEL.get(grade, 0)


def _valid(account, key, value):
    if key == "buy_grade":
        return value in GRADE_PRICE and unlocked(account, value)
    if key == "reserve_pt":
        return type(value) is int and RESERVE_RANGE[0] <= value <= RESERVE_RANGE[1]
    return False


def get(account):
    """目前策略;檔案缺少或值不合法的欄位用預設值。"""
    out = dict(DEFAULTS[account])
    saved = _json("strategy.json", {})
    cur = saved.get(account) if isinstance(saved, dict) else None
    for key, value in (cur or {}).items():
        if key in out and _valid(account, key, value):
            out[key] = value
    return out


def change(account, key, value, reason, now=None, user=False):
    """改一個欄位。回傳 (成功?, 訊息)。user=True:使用者自己下令,不受 3 天限制。"""
    now = now or datetime.datetime.now()
    if account not in DEFAULTS or key not in DEFAULTS[account]:
        return False, f"不能改 {account}.{key}"
    if key == "reserve_pt":
        try:
            value = int(value)
        except ValueError:
            return False, "reserve_pt 要是整數"
    if not _valid(account, key, value):
        return False, f"{key} 的值 {value} 超出範圍,或 {account} 的場主等級還不能用"
    if not reason.strip():
        return False, "要寫理由"
    old = get(account)[key]
    if old == value:
        return False, f"{account}.{key} 已經是 {value}"
    for r in reversed(_lines("strategy_log.jsonl")):
        if not user and r["account"] == account and r["key"] == key:
            ok_at = datetime.datetime.fromisoformat(r["t"]) + datetime.timedelta(days=HOLD_DAYS)
            if now < ok_at:
                return False, f"{account}.{key} 在 {r['t'][:16]} 改過,{ok_at:%m-%d %H:%M} 之後才能再改"
            break
    data = {a: get(a) for a in DEFAULTS}
    data[account][key] = value
    tmp = _path("strategy.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _path("strategy.json"))
    _append("strategy_log.jsonl", [{"t": now.isoformat(timespec="seconds"), "account": account, "key": key,
                                    "old": old, "new": value, "reason": reason}])
    return True, f"已改 {account}.{key}:{old} → {value}"


def breeds():
    d = _json("pig_about.json", {"cols": [], "pigs": []})
    return [dict(zip(d["cols"], r)) for r in d["pigs"]]


def owned(account):
    """已收集的品種名。2026-12-14 起再加上 codex_scan.py 逐頁掃到的圖鑑(codex_<acct>.json),
    賺錢號的「已出貨品種」落後於圖鑑(36 vs 48 種),只用它會算錯未收集數。
    BLUE = 圖鑑已裁圖 + 出貨過待裁圖 + codex_blue.json;賺錢號 = 出貨過的品種 + codex_money.json。"""
    scanned = {x["name"] for x in _json(f"codex_{account}.json", {}).get("collected", []) if x.get("pNo") is not None}
    if account == "money":
        return set(_json("money_state.json", {}).get("已出貨品種", [])) | scanned
    nos = {int(x) for x in _json("farm_state.json", {}).get("codex_img", [])}
    nos |= {int(x) for x in _json("codex_pending.json", [])}
    return {b["name"] for b in breeds() if b["pNo"] in nos} | scanned


def record(account, kind, names, have, **extra):
    """寫進出貨紀錄。names 裡的 None = 進了貨但認不出品種;have = 這次巡場前已收集的品種。"""
    info = {b["name"]: b for b in breeds()}
    t = datetime.datetime.now().isoformat(timespec="seconds")
    rows = []
    for name in names:
        b = info.get(name, {})
        rows.append(dict(t=t, account=account, kind=kind, name=name, rare=b.get("rare"), list_price=b.get("price"),
                         new=bool(b) and name not in have, **extra))
    _append("events.jsonl", rows)


def report(days=7, now=None):
    now = now or datetime.datetime.now()
    since = (now - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    events = [e for e in _lines("events.jsonl") if e["t"] >= since]
    out = []
    try:
        import hunt_plan
        rates = hunt_plan.buy_rates()
    except Exception:                       # noqa: BLE001  讀不到機率表 → 退回等機率平均
        rates = {}
    for account in DEFAULTS:
        have = owned(account)
        out.append(f"=== {account}:目前 {get(account)},已收集 {len(have)} 種")
        mine = [e for e in events if e["account"] == account]
        if not mine:
            out.append(f"近 {days} 天沒有進出貨紀錄")
        buys = collections.defaultdict(list)
        for e in mine:
            if e["kind"] == "buy":
                buys[e["grade"]].append(e)
        for grade, es in sorted(buys.items()):
            known = [e for e in es if e["list_price"] is not None]
            avg = round(sum(e["list_price"] for e in known) / len(known)) if known else "?"
            out.append(f"實際進貨 {grade}級 {len(es)} 頭(花 {GRADE_PRICE[grade] * len(es)}pt):認出 {len(known)} 頭,"
                       f"平均牌價 {avg},新品種 {sum(e['new'] for e in es)} 頭")
        ships = [e for e in mine if e["kind"] == "ship"]
        if ships:
            out.append(f"實際出貨 {len(ships)} 頭:牌價合計 {sum(e['list_price'] or 0 for e in ships)},"
                       f"新品種 {sum(e['new'] for e in ships)} 頭,病豬 {sum(e['name'] == '病豬' for e in ships)} 頭")
        if n := sum(e["kind"] == "gone" for e in mine):
            out.append(f"另有 {n} 頭不是巡場出貨(使用者自己出貨/拍賣等;12-22 14:00 起才有記,不用查)")
        for grade, price in GRADE_PRICE.items():
            pool = [b for b in breeds() if grade in b["rank"]]
            if not pool:
                continue
            left = [b for b in pool if b["name"] not in have]
            lock = "" if unlocked(account, grade) else "[未解鎖]"
            graze = sum(bool(b["isExer"]) for b in pool)
            # 2026-12-22:平均照真實進貨機率加權(以前當成每種一樣;C 級其實多半抽到便宜的 ★1)
            w = {b["pNo"]: rates.get(grade, {}).get(b["pNo"], 0) for b in pool}
            tot = sum(w.values())
            mean = lambda k: sum(b[k] * w[b["pNo"]] for b in pool) / tot if tot else sum(b[k] for b in pool) / len(pool)
            out.append(f"品種池 {grade}級{lock}(進價 {price}):{len(pool)} 種,要放牧 {graze} 種,未收集 {len(left)} 種"
                       + (f"(抽中機率合計 {sum(w[b['pNo']] for b in left) / tot:.1%})" if tot else "")
                       + f",平均牌價 {round(mean('price'))},平均成豬 {mean('lifespan'):.1f} 小時")
    out.append("沒有放牧場的帳號,要放牧的豬會養成雜種豬:" + "、".join(
        f"{a} {'有' if _json(STATE[a], {}).get('equipment', {}).get('放牧場') else '沒有'}放牧場" for a in DEFAULTS))
    out.append("註:品種池平均照進貨機率加權(docs\\pig-farm-mix-pig-list.md 取得方式欄);牌價不一定等於實際出貨收入。")
    changes = _lines("strategy_log.jsonl")[-5:]
    out.append("最近的策略修改:" + ("無" if not changes else ""))
    out += [f"  {c['t'][:16]} {c['account']}.{c['key']} {c['old']} → {c['new']}:{c['reason']}" for c in changes]
    return "\n".join(out)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report")
    r.add_argument("--days", type=int, default=7)
    s = sub.add_parser("set")
    s.add_argument("account", choices=list(DEFAULTS))
    s.add_argument("key")
    s.add_argument("value")
    s.add_argument("--reason", required=True)
    s.add_argument("--user", action="store_true", help="使用者在對話中直接指定,略過 3 天限制")
    a = ap.parse_args()
    if a.cmd == "report":
        print(report(a.days))
        return 0
    ok, msg = change(a.account, a.key, a.value, a.reason, user=a.user)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

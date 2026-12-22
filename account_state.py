# -*- coding: utf-8 -*-
"""產生 account_state.md:兩個帳號的狀態,給 AI 讀了之後再提建議(取代 account_overview.py/.html)。
資料來源:account_snapshot.json(場主資訊/廣場/圖鑑各卷,ADB 實讀)、codex_blue.json / codex_money.json(codex_scan.py 逐頁掃圖鑑)、
farm_state.json / money_state.json、weekly_blue.json / weekly_money.json、pig_about.json(品種表)。
用法: python account_state.py
重讀遊戲數字:rank_info.py [money](截圖 + 印 OCR_SET=…)→ account_state.py set …;
圖鑑 → python codex_scan.py blue|money(它自己建 lock;不要先建,否則它會略過)。
2026-12-14:升級條件改成各帳號各存一份(set … upgrade=);每次 set 存一筆到 account_snapshot_hist.jsonl,
  並印出「變化(與 MM/DD 比)」,日報用它決定要不要寫帳號狀態那行。小屋豬名單改讀最近一次自動巡場 log 的「現況」。
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
def J(n, d=None):
    try: return json.load(open(os.path.join(HERE, n), encoding="utf-8-sig"))
    except Exception: return {} if d is None else d

# 子命令:python account_state.py set blue|money days=8 codex=56 breed=4 ship_heads=78 ship_pt=236420 rank=367970 vols=13,14,12,5,10,2 plaza=0/4 [upgrade=100,93,25]
# 把 AI 從 captures\rank_*.png / plaza_*.png / codex_tabs*_*.png 讀到的數字存進 account_snapshot.json,再產生 md。
if len(sys.argv) > 2 and sys.argv[1] == "set":
    nm = {"blue": "BLUE", "money": "賺錢號"}[sys.argv[2]]
    sn = J("account_snapshot.json"); g = sn[nm]
    for kv in sys.argv[3:]:
        k, v = kv.split("=", 1)
        if k in ("days", "codex", "breed", "ship_heads", "ship_pt", "rank"): g[k] = int(v)
        elif k == "vols":
            tot = [x[2] for x in g["volumes"]]
            g["volumes"] = [[i + 1, int(a), tot[i]] for i, a in enumerate(v.split(","))]
        elif k == "plaza":
            a, b = v.split("/"); g["plaza"]["count"], g["plaza"]["cap"] = int(a), int(b)
            if int(a) == 0: g["plaza"]["pigs"] = []
        elif k == "upgrade":
            a, b, c = (int(x) for x in v.split(",")); g["upgrade"] = {"ship_heads": a, "codex": b, "breed": c}
        else: sys.exit(f"未知欄位 {k}")
    sn["read_at"] = time.strftime("%Y-%m-%d %H:%M")
    json.dump(sn, open(os.path.join(HERE, "account_snapshot.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("snapshot 已更新", nm)
    # 變化:和「今天以前」最後一筆比(同一天重跑不會把自己當基準)
    KEYS = (("codex", "圖鑑"), ("ship_heads", "出貨頭數"), ("breed", "配種"), ("days", "天數"))
    cur = {k: g.get(k) for k, _ in KEYS}
    cur.update(vols=[x[1] for x in g["volumes"]], plaza=f"{g['plaza']['count']}/{g['plaza']['cap']}",
               upgrade=g.get("upgrade") or sn.get("upgrade"))
    hp = os.path.join(HERE, "account_snapshot_hist.jsonl")
    today = time.strftime("%Y-%m-%d")
    prev = None
    try:
        for ln in open(hp, encoding="utf-8"):
            try: r = json.loads(ln)
            except ValueError: continue
            if r.get("acct") == nm and r.get("date") < today: prev = r
    except OSError:
        pass
    with open(hp, "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(date=today, t=sn["read_at"], acct=nm, **cur), ensure_ascii=False) + "\n")
    if prev:
        ch = [f"{lab} {prev.get(k)}→{cur[k]}" for k, lab in KEYS if k != "days" and prev.get(k) != cur[k]]
        if prev.get("plaza") != cur["plaza"]: ch.append(f"廣場 {prev.get('plaza')}→{cur['plaza']}")
        if prev.get("upgrade") and prev.get("upgrade") != cur["upgrade"]:
            ch.append("升級條件變了(升級了?)")
        print(f"變化(與 {prev['date'][5:].replace('-', '/')} 比):" + ("、".join(ch) if ch else "無"))
    else:
        print("變化:沒有更早的紀錄可比")
snap, farm, money = J("account_snapshot.json"), J("farm_state.json"), J("money_state.json")
about = J("pig_about.json")
cols = about["cols"]; iN, iL, iR, iF = cols.index("name"), cols.index("list"), cols.index("rank"), cols.index("eatable")
sp = {r[0]: r for r in about["pigs"]}
def load_hunt():
    """pig-list 主表「取得方式」欄 → {pNo: (最高機率的狩獵券選項 list, 是否可配種)}。第一次出現為準(主表在前)。"""
    import re
    out, ci = {}, None
    try:
        lines = open(os.path.join(HERE, "docs", "pig-farm-mix-pig-list.md"), encoding="utf-8").read().splitlines()
    except OSError:
        return out
    for ln in lines:
        if not ln.startswith("|"): continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if "取得方式" in cells: ci = cells.index("取得方式"); continue
        m = re.fullmatch(r"#(\d+)", cells[0]) if cells else None
        if not m or ci is None or len(cells) <= ci or int(m.group(1)) in out: continue
        cell = cells[ci]
        t = [(float(p), f"{k} {p}%") for k, p in re.findall(r"([^、\s]+?券) ([\d.]+)%", cell)]
        t.sort(key=lambda x: -x[0])
        out[int(m.group(1))] = ([x[1] for x in t[:2]], "配種" in cell)
    return out
hunt = load_hunt()
accts = [("BLUE", "blue", farm, J("weekly_blue.json"), J("codex_blue.json")),
         ("賺錢號", "money", money, J("weekly_money.json"), J("codex_money.json"))]
def up_of(name):
    return snap[name].get("upgrade") or snap.get("upgrade") or {"ship_heads": "?", "codex": "?", "breed": "?"}
def pen_now(key):
    """最近一次自動巡場 log 的「現況」:[(時間, [行])]。讀不到 → (None, [])。"""
    import re
    try:
        text = open(os.path.join(HERE, "logs", "hourly_auto_money.log" if key == "money" else "hourly_auto.log"),
                    encoding="utf-8", errors="replace").read()
    except OSError:
        return None, []
    for b in reversed([x for x in re.split(r"(?m)^(?====== )", text) if x.startswith("===== ")]):
        if "現況:" in b:
            t = b[6:22]
            rows = []
            for ln in b.split("現況:", 1)[1].splitlines()[1:]:
                if not ln.startswith("  no"):
                    break
                m = re.match(r"\s+no(\d+) ([♀♂]) (.+?)★(\d)(?:.*?(預計\S+ \S+))?", ln)
                if not m:
                    rows.append(ln.strip()[:60]); continue
                rows.append(f"#{m.group(1)} {m.group(3)}{m.group(2)}★{m.group(4)}" + (f" {m.group(5)}" if m.group(5) else ""))
            return t, rows
    return None, []
L = []
w = L.append
w("# 養豬場MIX 帳號狀態(給 AI 讀)")
w("")
w(f"- 產生時間:{time.strftime('%Y-%m-%d %H:%M')}(`python account_state.py` 重新產生)")
w(f"- 遊戲內實讀時間:{snap['read_at']}(場主資訊、廣場、圖鑑各卷);圖鑑品種名單:各帳號 codex_*.json 的 read_at")
w("- 用法:AI 要給進貨等級/保留點數/設備/出貨/任務/配種建議前先讀這份;數字以遊戲內實讀為準,state 檔的 `pt` 是巡場當下記錄、可能落後。")
for name, key, s, wk, cx in accts:
    if cx and cx.get("total") != snap[name]["codex"]:
        w(f"- ⚠ {name}:場主資訊圖鑑 {snap[name]['codex']} 種,但品種名單({cx.get('read_at')})只有 {cx.get('total')} 種 → 先跑 `python codex_scan.py {key}` 再重產生")
        print(f"需要重掃圖鑑:python codex_scan.py {key}(名單 {cx.get('total')} ≠ 場主資訊 {snap[name]['codex']})")
w("")
for name, key, s, wk, cx in accts:
    g = snap[name]; eq = s.get("equipment", {}); up = up_of(name)
    w(f"## {name}")
    w("")
    w("### 場主資訊")
    w(f"- 點數:{s.get('pt')}(保留點數 {s.get('reserve_pt', '?')});遊戲天數 {g['days']};場主排名 {g['rank']}")
    w(f"- 總出貨頭數 {g['ship_heads']}(狀態檔 shipped_total={s.get('shipped_total')});總出貨點數 {g['ship_pt']}")
    w(f"- 圖鑑登錄 {g['codex']}/{g['codex_total']};配種次數 {g['breed']}")
    w(f"- 下一級升級條件(本帳號):總出貨 {up['ship_heads']} 頭、圖鑑 {up['codex']} 種、配種 {up['breed']} 次")
    w(f"- 距升級:出貨 {g['ship_heads']}/{up['ship_heads']}、圖鑑 {g['codex']}/{up['codex']}、配種 {g['breed']}/{up['breed']}")
    w("")
    w("### 設備與小屋/廣場")
    w(f"- 小屋上限 {eq.get('小屋上限')};廣場 {g['plaza']['count']}/{g['plaza']['cap']} 頭" + ("(空)" if not g['plaza']['count'] else ""))
    w(f"- 空調機:{'有' if eq.get('空調機') else '無'};放牧場:{'有' if eq.get('放牧場') else '無'};木屑地板到期:{eq.get('木屑地板到期')}")
    pt_t, pen = pen_now(key)
    if pen:
        w(f"- 小屋豬(最近一次自動巡場 {pt_t} 的現況,{len(pen)} 頭;★=星等,預計=成豬可出貨時間):")
        for x in pen:
            w(f"  - {x}")
    else:
        w("- 小屋豬:讀不到最近一次自動巡場的現況(logs\\hourly_auto*.log)")
    # 2026-12-22:breed_log 是 12-14 手動讀的,沒有程式會更新 → 只列 3 天內的,免得 AI 拿舊紀錄給建議
    recent = [(a, t) for a, t in g["breed_log"] if t >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 3 * 86400))]
    if recent:
        w("- 配種記錄(新→舊):" + "、".join(f"{a} {t}" for a, t in recent))
    w("")
    w(f"### 週任務(截止 {wk.get('deadline')},更新 {wk.get('updated')})")
    for m in wk.get("missions", []):
        w(f"- {m['task']}:{m['progress']}/{m['target']}{m['unit']}({m['status']});獎勵 {m['reward']}×{m.get('qty')}")
    for m in wk.get("others", []):
        w(f"- [活動] {m['task']}:{m['progress']}/{m['target']}{m['unit']}({m['status']});獎勵 {m['reward']}")
    w("")
    w("### 圖鑑各卷")
    w("- " + "、".join(f"卷{v} {a}/{b}" for v, a, b in g["volumes"]))
    w("")
    col = cx.get("collected", [])
    if col:
        w(f"### 已收錄品種({len(col)} 種;codex_scan.py 逐頁比對,{cx.get('read_at')};格式 卷-頁-格 pNo 名稱 進貨等級 食物編號)")
        for x in col:
            r = sp.get(x["pNo"])
            extra = f"{r[iR] or '-'} {r[iF] or '不挑'}" if r else ""
            w(f"- {x['list']} #{x['pNo']} {x['name']} {extra}".rstrip())
        w("")
        have = {x["pNo"] for x in col}
        miss = {}
        for r in about["pigs"]:
            v = int(str(r[iL]).split()[0])
            if r[0] not in have and 1 <= v <= 6:
                foods = {"1": "雜糧", "2": "素食MIX", "3": "紅薯", "4": "玉米", "5": "草本飼料", "6": "橡子", "7": "高級MIX", "8": "松露"}
                food = "+".join(foods.get(c, c) for c in str(r[iF] or "")) if r[iF] else ""
                info = f"★{r[cols.index('rare')]} " + (r[iR] if r[iR] else "不可進貨")
                if not r[iR]:
                    tk, br = hunt.get(int(r[0]), ([], False))
                    info += "[狩獵 " + "、".join(tk) + "]" if tk else ("[僅配種]" if br else "[取得方式未列,查 pig-list]")
                if r[cols.index("isExer")]: info += " 放牧"
                if food: info += " " + food
                miss.setdefault(v, []).append(f"{r[iL].replace(' ', '-')} #{r[0]} {r[iN]}({info})")
        w(f"### 未收錄品種({sum(len(x) for x in miss.values())} 種,依 pig_about.json 卷 1–6;該表約 190 列、含少數變體,與遊戲 186 差幾種屬正常;括號內=星數 進貨等級 放牧 食物;不可進貨者 [狩獵 …]=pig-list 中機率最高的最多 2 種券(Artifact 機率,須結合候選顏色解讀,券價見 guide;草原/山林一開始就能用,日本/亞洲/歐洲/美洲和西印度群島/大洋洲 = 全球狩獵,需場主等級 4;要看全部選項才查 docs/pig-farm-mix-pig-list.md 該編號)、[僅配種]=只能配種)")
        for v in sorted(miss):
            w(f"- 卷{v}:" + "、".join(miss[v]))
        w("")
    if key == "money" and s.get("已出貨品種"):
        w(f"(賺錢號狀態檔 已出貨品種 {len(s['已出貨品種'])} 種,落後於圖鑑;以上方名單為準)")
        w("")
open(os.path.join(HERE, "account_state.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
print("account_state.md", len(L), "lines")


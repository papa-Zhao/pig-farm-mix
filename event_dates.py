r"""活動哪天開始、哪天結束、領獎到什麼時候(2027-01-01,使用者要求「將之後每次活動加入自動化流程內」)。只讀檔案和網頁,不碰遊戲畫面。

    python event_dates.py            # 現在讀一次、印出來
    python event_dates.py --show     # 只印記過的

- 遊戲檔案 event.plist 列著活動緞帶的圖名,新活動開始前約 10 天就有:20270108_ribbon.png = 2027-01-08 12:00 開始。
  2023 年以來要報名的 49 場,全部 12:00 開始、剛好 6 天,領獎到結束後第 3 天 23:59 → 官方活動頁還沒寫好時先照這個算。
- 官方活動頁 http://pig2cnt.j-o-e.jp/pigeventcnt/270108/ 有正確日期和玩法。還沒公布時是空的 → 每次讀都再看一次。
- 2026_hunt_ribbon.png = 抓得到 2026 年月限定豬的期間限定狩獵場(2027-01-01 12:00 ~ 01-03 12:00);看板預告讀得到就用看板的。
兩個帳號的活動一樣,共用狀態檔 event_list.json。畫面上的報名、領獎在 event_board.py。一年有哪些活動、每種怎麼玩看 docs/events.md。
"""
import datetime as dt, html, json, os, re, sys, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "event_list.json")
PLIST = "/data/data/jp.j_o_e.NewPigCnt/files/event.plist"
URL = "http://pig2cnt.j-o-e.jp/pigeventcnt/%y%m%d/"
FMT = "%Y-%m-%d %H:%M"
AGAIN = 12                        # 隔幾小時重讀一次
KINDS = (("幸運寶箱", "寶箱"), ("幸運骰子", "骰子"), ("BINGO|賓果", "賓果"), ("集章", "集章"), ("團體排名|排名獎", "排名"), ("總體重|000kg", "體重"), ("出貨", "出貨"))


def when(s):
    try:
        return dt.datetime.strptime(s or "", FMT)
    except (ValueError, TypeError):
        return None


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(d):
    tmp = f"{STATE}.{os.getpid()}.tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def ribbons(text):
    """event.plist 的文字 → ([活動開始時間], [期間限定狩獵場抓的是哪幾年的豬])。"""
    days = []
    for s in sorted(set(re.findall(r"(?<!\d)(20\d{6})_ribbon", text))):
        try:
            days.append(dt.datetime.strptime(s, "%Y%m%d").replace(hour=12))
        except ValueError:
            pass
    return days, sorted({int(y) for y in re.findall(r"(?<!\d)(20\d\d)_hunt_ribbon", text)})


def usual(start, end=None):
    """照以前每一場的規律算:6 天,領獎從結束到第 3 天 23:59。"""
    end = end or start + dt.timedelta(days=6)
    last = (end + dt.timedelta(days=3)).replace(hour=23, minute=59)
    return dict(start=start.strftime(FMT), end=end.strftime(FMT), claim_from=end.strftime(FMT), claim_to=last.strftime(FMT))


def page_text(h):
    """網頁原始碼 → 去空白的文字。"""
    h = re.sub(r"(?is)<(script|style|head)\b.*?</\1>|<!--.*?-->", "", h)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "|", h)))


def periods(text, now):
    """活動頁的文字(去空白)→ (活動開始, 結束, 領獎開始, 領獎結束),讀不到的是 None。
    各活動寫法不一樣:活動日期 / 活動期間、領取時間 / 領取期間、12/24(12:00) / 9月28日12:00。同一頁「下次活動預告」的日期不算。"""
    t = re.sub(r"[〜～~\-－—一]+", "~", text)
    one = r"(?:(\d{4})[年/])?(\d{1,2})[月/](\d{1,2})(?:日[(（]?|[(（])(\d{1,2})[:：](\d{2})[)）]?"

    def get(label):
        for m in re.finditer(label + r"\D{0,6}" + one + r"\D{0,3}" + one, t):
            if re.search("活動預告|年狩獵|限定狩獵", t[max(0, m.start() - 60):m.start()]):
                continue
            g = m.groups()
            y = int(g[0] or now.year)
            try:
                a = dt.datetime(y, *map(int, g[1:5]))
                b = dt.datetime(int(g[5] or y), *map(int, g[6:10]))
            except ValueError:
                continue
            if b < a:
                b = b.replace(year=b.year + 1)
            return a.strftime(FMT), b.strftime(FMT)
        return None, None
    return get("活動(?:日期|期間)") + get("領取(?:時間|期間)")


def kind_of(text):
    return next((k for w, k in KINDS if re.search(w, text)), "")


def prizes_of(text):
    """官方活動頁的獎勵 → ["10000 kg:摩艾與堆石矮牆(豬豬小屋柵欄)", "20 頭:香菇組合", …]。
    每一格寫成「門檻|獎品|(種類)」;「每出貨10頭豬…」「還有|2500kg|即可達成」這種不是。"""
    pat = (r"(?:出貨\|*(\d{2,3})\|*頭|(\d{4,5})kg(?:以上)?|(\d{1,2})賓果|(參加獎)|(完成集章獎)\|+[^|]*)"
           r"\|+([^|]{2,30})\|+[((]([^|]{2,14})[))](?=\||$)")
    out = []
    for n, kg, line, join, _, item, sort in re.findall(pat, text):
        tier = n and f"{n} 頭" or kg and f"{kg} kg" or line and f"{line} 賓果" or join or "集滿"
        out.append(f"{tier}:{item}" + ("" if sort == "道具" or sort in item else f"({sort})"))
    return out


def double_of(text):
    """官方活動頁列的變裝豬(出貨 1 頭算 2 頭)→ [豬名]。寫成「聖誕節變裝豬豬|雙眼皮豬|復刻!!|…|蟋蟀豬|NEW!!|活動詳細」;不像豬名就不列。"""
    m = re.search(r"\|[^|]{2,12}豬豬\|+((?:[^|]+\|+){5,40}?)活動詳", text)
    out = [x for x in re.split(r"\|+", m[1]) if x and not re.fullmatch(r"(?i)new!*|復刻!*", x)] if m else []
    return out if 5 <= len(out) <= 12 and all(re.fullmatch(r"[^\W\d_]{2,12}", x) for x in out) else []


def fetch(start):
    """官方活動頁的原始碼;那天沒有頁、還沒寫好 → "";連不上 → None。"""
    try:
        with urllib.request.urlopen(urllib.request.Request(start.strftime(URL), headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
            return r.read(400000).decode("utf-8", "replace")
    except urllib.error.HTTPError:
        return ""
    except Exception:                       # noqa: BLE001  連不上、讀一半斷掉 → 下次再讀
        return None


def read_page(start):
    """官方活動頁 → 去空白的文字;還沒公布、連不上 → ""。"""
    return page_text(fetch(start) or "")


def read_plist():
    import clean
    r = clean.adb("shell", "cat", PLIST)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def refresh(now=None, force=False, plist=read_plist, page=read_page):
    """隔 AGAIN 小時讀一次;讀不到就沿用記過的。回傳這次才知道的活動(給巡場紀錄用的一句話)。"""
    now, d = now or dt.datetime.now(), load()
    last = when(d.get("read"))
    if not force and last and dt.timedelta(0) <= now - last < dt.timedelta(hours=AGAIN):
        return []
    days, years = ribbons(plist())
    old = {k: e for k, e in (d.get("events") or {}).items() if (when(e.get("claim_to")) or now) + dt.timedelta(days=10) > now}
    new = []
    for a in days:
        key, u = a.strftime("%Y-%m-%d"), usual(a)
        if key not in old and when(u["claim_to"]) > now:
            old[key] = u
            new.append(key)
    for e in old.values():
        if not (e.get("kind") and e.get("prizes")) and when(e["claim_to"]) > now and (t := page(when(e["start"]))):
            got = periods(t, when(e["start"]))
            if got[0] and got[0][:10] == e["start"][:10]:          # 日期對得上才算這一場的頁面
                if got[2] != got[1]:                               # 領獎沒有從結束接著算 = 沒寫或打錯(2026-04-03 那頁寫「4月9日2:00～4月12日0:00」)→ 照規律
                    got = tuple(usual(when(got[0]), when(got[1])).values())
                kind = kind_of(t) or e.get("kind") or ""
                e.update({k: v for k, v in zip(("start", "end", "claim_from", "claim_to"), got) if v}, kind=kind, prizes=prizes_of(t), double=double_of(t))
    if days or years:
        d["hunts"] = years
    save(dict(d, read=now.strftime(FMT), events=dict(sorted(old.items()))))
    return [f"下一場活動 {old[k]['start'][5:]} ~ {old[k]['end'][5:]},到時自動報名" for k in new if when(old[k]["start"]) > now]


def events():
    """記過的活動,照開始時間排。時間都是 datetime。"""
    out = [dict(e, **{k: when(e.get(k)) for k in ("start", "end", "claim_from", "claim_to")}) for e in (load().get("events") or {}).values()]
    return sorted((e for e in out if e["start"] and e["end"]), key=lambda e: e["start"])


def hunts():
    """從緞帶圖名推的期間限定狩獵場 [(開始, 結束, 哪一年的豬)]:隔年 1/1 12:00 ~ 1/3 12:00。"""
    return [(dt.datetime(y + 1, 1, 1, 12), dt.datetime(y + 1, 1, 3, 12), y) for y in load().get("hunts") or []]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if "--show" not in sys.argv:
        print("\n".join(refresh(force=True)) or "沒有新的活動")
    for e in events():
        print(f"{e['start']:{FMT}} ~ {e['end']:{FMT}},領獎到 {e['claim_to']:{FMT}},{e.get('kind') or '官方頁還沒公布'}")
    for a, b, y in hunts():
        print(f"期間限定狩獵場 {a:{FMT}} ~ {b:{FMT}}({y} 年的豬)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

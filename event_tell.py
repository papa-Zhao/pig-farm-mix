r"""活動開始前一天用 Telegram 通知使用者(2027-01-01 使用者要求「之後活動前透過telegram先通知我」)。只讀檔案和網頁,不碰遊戲、不用 AI。

    python event_tell.py            # 接下來有哪些活動、下一場會傳什麼(只印,不傳)
    python event_tell.py --test     # 把下一場的通知試傳一次(標題寫「試傳」,不算傳過)

BLUE 的 sweeper.py 每 5 分鐘叫一次 tell():AHEAD 小時內要開始、還沒講過的活動 → 傳一則。兩個帳號的活動一樣,一場只傳一則。
活動都在 12:00 開始 → 平常是前一天 12:00 多收到;晚知道的(電腦關著、官方晚公布)只要還沒開始就馬上傳。
要報名的活動、期間限定狩獵場的日期在 event_dates.py、event_board.py。不用報名的(活動券 2 倍,約 5/29 和 12/29)遊戲檔案裡沒有,
官方活動頁只放一張圖 → 每 AGAIN 小時看接下來 LOOK 天有沒有新的頁。
官方頁的獎勵、算 2 頭的豬直接寫在通知裡,不附連結:使用者 2027-01-01 點開是 403(這台電腦開是空白頁,官方還沒寫;網站首頁真的是 403)。
傳過哪幾場記在 event_told.json(只有這支寫)。Telegram 沒送成由 notify.py 重試、補發。
"""
import datetime as dt, json, os, sys

import event_board, event_dates, notify
from event_dates import FMT, when

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "event_told.json")
AHEAD = 24                        # 開始前幾小時通知
LOOK, AGAIN = 3, 6                # 官方活動頁:往後看幾天、隔幾小時看一次
TWICE = "2倍"
# 種類 → (標題寫的名字, 玩法, 兩個 AI 帳號另外要說的)
KINDS = {"體重": ("總體重", "出貨的豬加起來夠重就有獎", ""),
         "出貨": ("出貨頭數", "出貨頭數夠就有獎,指定的變裝豬 1 頭算 2 頭", ""),
         "集章": ("集章", "出貨指定的 9 種豬來蓋章,出貨頭數夠也有獎", ";指定的 9 種會去狩獵場抓、自己養"),
         "骰子": ("幸運骰子", "出貨 1 頭得 1 顆骰子,到活動看板擲,湊滿道具可換豬的換裝動作;出貨頭數夠也有獎", ";骰子由 AI 去擲"),
         "賓果": ("賓果", "出貨 1 頭開 1 個號碼,連成線就有獎", ""),
         "排名": ("團體排名", "比出貨的種類數(老豬、病豬不算),排名獎看活動看板;出貨頭數夠也有獎", ";得獎要填寄送地址時會再通知你"),
         "寶箱": ("幸運寶箱", "出貨 1 頭得 1 把鑰匙,到活動看板開寶箱,湊滿道具可換豬的換裝動作;出貨頭數夠也有獎,指定的變裝豬 1 頭算 2 頭", ";寶箱由 AI 去開"),
         TWICE: ("活動券 2 倍", "出貨送的活動券變 2 倍,不用報名(以前都開 2~3 天)", "")}


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(d):
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def look(now, old):
    """官方活動頁有、遊戲檔案沒有的活動 → {開始時間: 種類}(看不出種類 = "")。連不上就留著記過的,下次再看。"""
    out = {k: v for k, v in old.items() if (when(k) or now) > now}
    known = {e["start"] for e in event_dates.events()}
    for n in range(LOOK + 1):
        a = (now + dt.timedelta(days=n)).replace(hour=12, minute=0, second=0, microsecond=0)
        if a <= now or a in known:
            continue
        h = event_dates.fetch(a)
        if h is None:
            break
        if "<img" in h:           # 還沒寫好的頁是空的
            out[a.strftime(FMT)] = TWICE if "Eticket" in h else event_dates.kind_of(event_dates.page_text(h))
    return out


def coming(now, pages):
    """還沒開始的活動,照開始時間排:[{start, end, claim_to, kind, prizes, double, src}]。src = 活動(會自動報名)/ 狩獵 / 網頁(只在官方頁看到)。"""
    out = [dict(e, src="活動") for e in event_dates.events()]
    for a, b, y in event_board.all_hunts():                 # 兩個帳號的看板都讀到同一場 → 只算一次
        if not any(x["src"] == "狩獵" and a < x["end"] and x["start"] < b for x in out):
            out.append(dict(start=a, end=b, year=y, src="狩獵"))
    out += [dict(start=when(k), kind=v, src="網頁") for k, v in pages.items() if when(k) and when(k) not in [x["start"] for x in out]]
    return sorted((x for x in out if x["start"] > now), key=lambda x: x["start"])


def day(t):
    return f"{t:%m/%d}({'一二三四五六日'[t.weekday()]}){t:%H:%M}"


def notice(e, now):
    """一場活動 → (標題, 內文)。"""
    a, hunt = e["start"], e["src"] == "狩獵"
    name, how, more = KINDS.get(e.get("kind") or "", ("", "", ""))
    if hunt:
        name, how = f"{e['year']} 年狩獵", f"期間限定狩獵場,用活動券抓得到 {e['year']} 年的月限定豬"
    near = {0: "今天", 1: "明天"}.get((a.date() - now.date()).days)
    title = "📅 " + (f"{near} {a:%H:%M}" if near else day(a)) + " 活動開始" + (f"|{name}" if name else "")
    if hunt:
        ai, you = "有活動券就自動去打", "活動券先留著"
    elif e["src"] == "活動":
        ai, you = "自動報名、先衝活動、領獎" + more, "先報名再出貨,報名前出的不算"
    else:
        ai, you = ("照常出貨", "") if e.get("kind") == TWICE else ("遊戲檔案裡沒有這一場,看板可以報名就會報", "")
    wait = e["src"] == "活動" and "prizes" not in e          # 官方頁還沒讀到
    import event_stamps
    nine = event_stamps.names(e) if e.get("kind") == "集章" and e["src"] == "活動" else None
    what = [("時間", day(a) + (f" ~ {day(e['end'])}" if e.get("end") else " 開始") + ("(照以前的規律,官方還沒公布)" if wait else "")),
            ("領獎", f"到 {day(e['claim_to'])}" if e.get("claim_to") else ""),
            ("玩法", how or "看活動看板"),
            ("獎勵", "官方還沒公布" if wait else "".join(f"<br>• {x}" for x in e.get("prizes") or [])),
            ("指定的豬", "" if nine is None else "、".join(nine) or "看小屋看板上的集章卡"),
            ("算 2 頭", "、".join(e.get("double") or []))]
    rows = lambda x: "<br>".join(f"<b>{k}</b>{'' if v.startswith('<br>') else ' '}{v}" for k, v in x if v)
    more = {"活動": "圖和細節:點遊戲小屋上方的活動看板", "網頁": "開始後點遊戲小屋上方的活動看板有細節"}.get(e["src"])       # 看板開始前 3 天就有預告;狩獵場的那幾天看板是空的
    return title, "<br><br>".join(x for x in (rows(what), rows([("BLUE、賺錢號", ai), ("你自己的帳號", you)]), more) if x)


def tell(now=None):
    """要開始了、還沒講過的活動 → 傳 Telegram。回傳這次傳了哪些(標題)。"""
    now, d = now or dt.datetime.now(), load()
    last, out = when(d.get("looked")), []
    if not last or not dt.timedelta(0) <= now - last < dt.timedelta(hours=AGAIN):
        d.update(pages=look(now, d.get("pages") or {}), looked=now.strftime(FMT))
        save(d)
    told = d["told"] = {k: v for k, v in (d.get("told") or {}).items() if (when(v) or now) + dt.timedelta(days=60) > now}
    for e in coming(now, d.get("pages") or {}):
        key = f"{'狩獵' if e['src'] == '狩獵' else '活動'} {e['start']:{FMT}}"
        if e["start"] - now > dt.timedelta(hours=AHEAD) or key in told:
            continue
        title, html = notice(e, now)
        told[key] = now.strftime(FMT)
        save(d)                                             # 先記再傳:記不進去就不傳,才不會每 5 分鐘傳一次
        try:
            notify.send(title, html)
        except Exception:
            del told[key]                                   # 沒交出去 → 5 分鐘後再試
            save(d)
            raise
        out.append(title)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    now, d = dt.datetime.now(), load()
    todo = coming(now, d.get("pages") or {})
    for e in todo:
        print(f"{e['start']:{FMT}} 開始({e['src']}):{e.get('kind') or e.get('year') or '官方頁還沒公布'},{max(e['start'] - dt.timedelta(hours=AHEAD), now):{FMT}} 之後通知")
    if not todo:
        print("現在不知道有什麼要開始的活動")
        return 0
    title, html = notice(todo[0], now)
    print(f"\n{title}\n\n{notify.plain(notify.to_text(html))}")
    if "--test" in sys.argv:
        return notify.run("(試傳)" + title, html)
    return 0


if __name__ == "__main__":
    sys.exit(main())

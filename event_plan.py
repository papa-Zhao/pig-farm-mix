r"""活動期間先把活動做完(使用者 2027-01-01:「之後有活動時依照當期活動而修改策略，優先完成當期活動」)。兩個帳號都一樣。只算、只讀檔案,不碰遊戲。

    python event_plan.py                       印兩個帳號現在照什麼做、下一場要做到哪裡
    python event_plan.py [money] --off | --on  這個帳號活動期間不改養法 / 再打開(報名、出貨、領獎照舊)
    python event_plan.py [money] --done        這一場不用再衝了(例如骰子、寶箱的道具已經湊滿)

報名了、最高獎還沒拿滿 → 先衝活動:
  - 空位先買最快能變成活動進度的等級(平常是 C:約 7 小時一頭,A 要約 14 小時)。期間限定狩獵場照樣最先;收圖鑑的狩獵、賺點數的進貨等衝完再說。
  - 進度從小屋的看板讀(巡場每輪最後讀一次);看板沒有數字的(賓果)、沒讀到的那幾輪,算自己的出貨紀錄。
  - 已經出的 + 小屋裡結束前會長成的夠了(多留 SPARE 頭)→ 馬上改回平常的養法。骰子、寶箱的道具越多越好 → 衝到結束。
  - 快結束了、或照現在的速度來不及 → 長成就出貨,不留著湊 10 次、也不養到 160kg。
  - 集章另外要出貨指定的 9 種豬 → 怎麼湊在 event_stamps.py。
  - 活動券 2 倍不用報名、也沒有要拿滿的獎 → 照平常養。
開始前 BEFORE_H 小時內長成的、開始了還沒報名成功的 → 先不出貨(報名前出的不算),最多等到開始後 LATE_H 小時。
模擬(2027-01-01,照 12 月的實際速度跑 300 次):兩個帳號都約第 3~4 天拿滿最高獎;照平常養,賺錢號 6 天拿得滿的只有 0~2 成。
狀態檔 event_plan_<帳號>.json(只有那個帳號的巡場寫)。
"""
import datetime as dt, json, math, os, re, sys

import event_board, event_dates
from event_dates import FMT

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = {"blue": "BLUE", "money": "賺錢號"}
SEC = "%Y-%m-%d %H:%M:%S"
# 種類 → (最高門檻, 單位);官方頁讀得到獎勵就用那裡寫的。賓果:號碼 1~70 不重複 → 出 70 頭整張卡一定全滿
GOALS = {"體重": (10000, "kg"), "出貨": (80, "頭"), "賓果": (70, "頭"), "集章": (50, "頭"), "排名": (80, "頭"), "骰子": (80, "頭"), "寶箱": (80, "頭")}
MORE = ("骰子", "寶箱")            # 出越多越好:1 頭 1 顆骰子 / 1 把鑰匙,5 種道具各要湊 20 個 → 衝到結束或 --done
KG = 128                          # 一頭大約幾公斤(12 月實際出貨:★1 平均 126、★2 131、★3 138)
SPARE = 2                         # 多備幾頭(有豬改放廣場配種、沒讀到看板時估的公斤數差一點)
LAST_H = 0.5                      # 結束前這麼久要長成才來得及(sweeper.py 在結束前約 20 分鐘多叫一輪巡場)
PER_DAY = 20                      # 全部買最快的,一天大約出幾頭(7 格;模擬 23,抓少一點)
HURRY_D = 1                       # 照 PER_DAY 做完之後剩不到這麼多天 → 長成就出貨
HOLD_H = 4                        # 留著湊 10 次最多 200 分鐘(feed10.HOLD_MAX_MIN)→ 結束前這麼久起長成就出貨
BEFORE_H, LATE_H = 1, 2
WORTH = 0.3                       # 這一級有這麼多機會在結束前長成,才為活動買


def load(acc):
    try:
        return json.load(open(os.path.join(HERE, f"event_plan_{acc}.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(acc, s):
    path = os.path.join(HERE, f"event_plan_{acc}.json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


# ---------- 現在是哪一場、要做到哪裡 ----------
def key(e):
    return e["start"].strftime(FMT)


def current(acc, now=None):
    """現在開著、已經報名的活動;沒有、關掉了(--off)→ None。"""
    b, s = event_board.load().get(acc, {}), load(acc)
    kind, e = event_board.stage(b, now or dt.datetime.now())
    if s.get("off") or kind != "open" or not event_board.finished(b, kind, e):
        return None
    return dict(e, kind=e.get("kind") or ("體重" if s.get("kg") == key(e) else ""))      # 官方頁讀不到種類 → 看過看板寫公斤就是體重


def goal(e):
    """拿到最高獎要多少 → (數字, 單位)。"""
    n, unit = GOALS.get(e["kind"], (80, "頭"))
    return max((int(x) for p in e.get("prizes") or [] for x in re.findall(rf"^(\d+) {unit}:", p)), default=n), unit


def waiting(acc, now=None):
    """快開始了、或開始了還沒報名成功 → 那場活動的開始時間:長成的先不出貨(報名前出的不算);不用等 → None。"""
    now, joined = now or dt.datetime.now(), event_board.load().get(acc, {}).get("joined")
    if load(acc).get("off"):
        return None
    return next((e["start"] for e in event_dates.events() if joined != key(e)
                 and e["start"] - dt.timedelta(hours=BEFORE_H) <= now < e["start"] + dt.timedelta(hours=LATE_H)), None)


# ---------- 進度 ----------
def face(text):
    """看板的字 → (數字, 單位);沒有數字 → None。「活動已報名|4523.5kg」= 公斤,遊戲固定寫一位小數 → 去掉標點再除以 10(0、1 常被認成 O、l)。
    「活動已報名|×98」= 頭數;排名活動有兩個數字,上面是種類數、下面是頭數 → 拿最後一個。"""
    if re.search("即將|還有", text or ""):
        return None
    for line in reversed((text or "").split("|")):
        if m := re.search(r"([\dOoIl.,·・:]+)kg$", line, re.I):
            d = re.sub(r"\D", "", re.sub("[Il]", "1", re.sub("[Oo]", "0", m[1])))
            return (int(d) / 10, "kg") if len(d) > 1 else None
        if m := re.search(r"(\d+)\D*$", line):
            return int(m[1]), "頭"
    return None


def ships(acc, since):
    """since(含秒)之後這個帳號的出貨紀錄 → [豬名]。"""
    out = []
    try:
        for line in open(os.path.join(HERE, "events.jsonl"), encoding="utf-8"):
            if since[:10] <= line[7:17]:                    # {"t": "2027-01-08T…:先看日期,不用整行解析
                x = json.loads(line)
                if x.get("account") == acc and x.get("kind") == "ship" and x["t"][:19].replace("T", " ") > since:
                    out.append(x.get("name"))
    except (OSError, ValueError, KeyError):
        pass
    return out


def begin(acc, e):
    """報名的時間(含秒):之後出的貨才算。"""
    return max(event_board.load().get(acc, {}).get("joined_at") or "", key(e)) + ":00"


def book(acc, e):
    """這一場的進度紀錄 {event, n = 看板上次的數字, at = 那時候};換場了 → 從報名的時候重新算。"""
    s = load(acc)
    if s.get("event") != key(e):
        s = dict({k: s[k] for k in ("off", "done", "kg") if k in s}, event=key(e), n=0, at=begin(acc, e))
    return s


def so_far(acc, e):
    """到現在做了多少:看板上次的數字 + 之後自己出的。"""
    s = book(acc, e)
    return s["n"] + len(ships(acc, s["at"])) * (KG if goal(e)[1] == "kg" else 1)


def note(acc, text, now=None):
    """記下巡場最後讀到的看板。要在這一輪的出貨寫進 events.jsonl 之後才叫(at 之後的出貨才會再加上去)。回傳有沒有採用。
    跟自己的出貨紀錄差太多 → 可能讀錯,先不採用;下一次讀到的接得上(使用者自己也出了貨)才算。"""
    now, got = now or dt.datetime.now(), face(text)
    e = current(acc, now) if got else None
    if not e:
        return False
    s, (v, unit) = book(acc, e), got
    if unit == "kg" and not e["kind"]:
        s["kg"], e["kind"] = key(e), "體重"
    if unit != goal(e)[1]:
        return False
    per = 200 if unit == "kg" else 2                        # 2:變裝豬 1 頭算 2 頭
    fits = lambda n, at: n <= v <= n + (len(ships(acc, at)) + 3) * per
    ok = fits(s["n"], s["at"]) or "odd" in s and fits(*s["odd"])
    if ok:
        s.pop("odd", None)
        s.update(n=v, at=now.strftime(SEC))
    else:
        s["odd"] = [v, now.strftime(SEC)]
    save(acc, s)
    return ok


def eta(t, now):
    """現況的長成時間「MM-DD HH:MM」(沒有年份)或「可出貨」→ datetime。"""
    if t == "可出貨":
        return now
    x = dt.datetime.strptime(f"{now.year}-{t}", FMT)
    days = (x - now).days
    return x if abs(days) <= 180 else x.replace(year=now.year + (1 if days < 0 else -1))


def status(acc, pigs=(), now=None):
    """要衝的活動現在怎麼樣;沒有活動、不用衝 → None。pigs = 小屋和放牧場每頭的長成時間(現況的寫法)。
    need = 還要再買幾頭才夠(MORE 那幾種沒有上限 → 99)、coming = 小屋裡趕得上的、left = 還剩幾小時。"""
    now = now or dt.datetime.now()
    e = current(acc, now)
    if not e or load(acc).get("done") == key(e):
        return None
    (target, unit), have, more = goal(e), so_far(acc, e), e["kind"] in MORE
    coming = sum(eta(t, now) <= e["end"] - dt.timedelta(hours=LAST_H) for t in pigs)
    need = 99 if more else 0 if have >= target else max(0, math.ceil((target - have) / (KG if unit == "kg" else 1)) + SPARE - coming)
    return dict(e=e, kind=e["kind"], target=target, unit=unit, have=have, coming=coming, more=more, need=need, left=(e["end"] - now).total_seconds() / 3600)


def hurry(acc, at, now=None):
    """at 時長成的豬留著再餵,會害活動做不完 → True。快結束了、或照現在的速度做完剩不到 HURRY_D 天。"""
    now = now or dt.datetime.now()
    st = status(acc, (), now)
    if not st or not st["need"]:
        return False
    return at + dt.timedelta(hours=HOLD_H) > st["e"]["end"] or not st["more"] and st["need"] / PER_DAY > st["left"] / 24 - HURRY_D


# ---------- 空位買什麼 ----------
def grades(left, rates=None, about=None):
    """還剩 left 小時,每一級一格一天能換成幾頭活動進度 → [(頭, 等級, 結束前長得成的機會)],多的先。"""
    import hunt_plan, stock_plan
    about, out = about or hunt_plan.about(), []
    for g, pool in (rates or hunt_plan.buy_rates()).items():
        life = {n: about[n]["life"] or 12 for n in pool if n in about}
        total = sum(pool[n] for n in life) or 1
        ok = sum(pool[n] for n, h in life.items() if h * stock_plan.GROW <= left - LAST_H) / total
        out.append((ok * 24 / (sum(pool[n] * stock_plan.slot_hours(h) for n, h in life.items()) / total or 1), g, ok))
    return sorted(out, reverse=True)


def buy(acc, pigs, free_pt, now=None):
    """空位要不要先為活動買 → (等級, 最多幾頭, 一句說明);不用、來不及長大、點數不夠 → None。"""
    import strategy
    st = status(acc, pigs, now)
    if not st or not st["need"]:
        return None
    best = next(((g, ok) for _, g, ok in grades(st["left"]) if free_pt >= strategy.GRADE_PRICE[g] and strategy.unlocked(acc, g)), None)
    return (best[0], st["need"], f"活動優先({line(st)})") if best and best[1] >= WORTH else None


def line(st):
    """進度一句話。"""
    if st["more"]:
        return f"{st['kind']},已出 {st['have']} 頭、越多越好"
    return f"{st['kind'] or '活動'} {st['have']:g}/{st['target']}{st['unit']}" + (f",小屋裡還有 {st['coming']} 頭趕得上" if st["coming"] else "")


def short(acc, now=None):
    """日報用的進度「45/80頭」、集章「45/50頭,指定 5/9 種,還差 …」;沒有活動 → ""。"""
    st = status(acc, (), now)
    if not st:
        return ""
    import event_stamps
    return f"{st['have']:g}" + ("" if st["more"] else f"/{st['target']}") + st["unit"] + (f",{x}" if (x := event_stamps.text(acc, now)) else "")


def main():
    import event_stamps
    sys.stdout.reconfigure(encoding="utf-8")
    now, acc = dt.datetime.now(), "money" if "money" in sys.argv else "blue"
    s = load(acc)
    if "--off" in sys.argv or "--on" in sys.argv:
        save(acc, dict(s, off="--off" in sys.argv))
    if "--done" in sys.argv:
        if not (e := current(acc, now)):
            sys.exit("現在沒有在衝的活動")
        save(acc, dict(s, done=key(e)))
    for a, name in NAME.items():
        st = status(a, (), now)
        print(f"{name}:" + ("活動期間不改養法(--on 再打開)" if load(a).get("off") else "現在沒有要衝的活動" if not st else
                            line(st) + ("" if st["more"] or not st["need"] else f",還要約 {st['need']} 頭(沒扣小屋裡的)") + f",到 {st['e']['end']:{FMT}}")
              + (f"\n  {x}" if st and (x := event_stamps.text(a, now)) else ""))
    for e in event_dates.events():
        if e["start"] > now:
            n, unit = goal(dict(e, kind=e.get("kind") or ""))
            print(f"下一場 {key(e)} ~ {e['end']:{FMT}} {e.get('kind') or '(官方頁還沒公布種類)'}:先做到 {n}{unit},空位買 " + " > ".join(f"{g}級({v:.1f} 頭/格/天)" for v, g, _ in grades(144)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

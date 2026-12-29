r"""從遊戲記憶體讀豬種資料表(pig_about):吃什麼、最少幾次、要不要放牧、幾小時長成。只讀,不點遊戲(2026-12-29)。

攻略站還沒收錄的新活動豬,遊戲自己的表裡早就寫了:#1222 漢堡豬照預設值只餵雜糧,12-23、12-29 兩次都變成雜種豬,
牠要雜糧和素食MIX 都吃過。遊戲畫小屋裡的豬會查這張表,查過的資料頁在記憶體裡留一下 → 小屋有這種豬就掃得到
(兩台 12 頭實測,11 頭在 16 秒內讀到,多半第一次就有);不在小屋的種類讀不到是正常的。
和圖鑑網站比過 304 種,養法都對得上。特別的豬遊戲寫「養成方法不明」→ 不採用,照舊上攻略站查。

    python pig_table.py [money] 1222 1223     # 印出養法;不寫編號 = 現在讀得到的全部
"""
import datetime, os, re, struct, sys, time

# SQLite 的一列:標頭長度、24 欄的型別、內容。開頭固定是 空、編號、空字串、名字 … 飼料、間隔、次數、兩種、放牧
HEAD = re.compile(rb"[\x19-\x20]\x00[\x01\x02][\x00\x0d-\x4f][\x13-\x7f][\x00\x0d-\x4f][\x00\x0d-\x4f][\x00\x01\x08\x09]{4}")
SIZE = (0, 1, 2, 3, 4, 6, 8, 8, 0, 0)                   # 型別 0~9 的內容各占幾個位元組(7 = 小數,8、9 = 直接就是 0、1)
NO, NAME, FOODS, GAP, TIMES, GRAZE, HINT, STAR, PRICE, LOW, YOUNG, HOURS, PLACE, BIG, SMALL, START, END = 1, 3, 5, 6, 7, 9, 10, 12, 13, 14, 15, 16, 17, 20, 21, 22, 23
DATE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")


def record(b, j):
    """b[j:] 開始的一列 → 24 欄;對不上 → None。"""
    end, kinds, out = j + b[j], [], []
    j += 1
    while j < end:
        t, j = b[j], j + 1
        if t > 127:
            t, j = (t & 127) << 7 | b[j], j + 1
        kinds.append(t)
    if j != end or len(kinds) != 24 or any(t in (10, 11) or t > 11 and t % 2 == 0 for t in kinds):
        return None
    for t in kinds:
        n = SIZE[t] if t < 10 else (t - 13) // 2
        x, j = b[j:j + n], j + n
        if len(x) < n:
            return None
        out.append(None if t == 0 else t - 8 if t in (8, 9) else struct.unpack(">d", x)[0] if t == 7
                   else int.from_bytes(x, "big", signed=True) if t < 7 else x.decode("utf-8"))
    return out


def rows_in(data):
    """一塊記憶體裡完整的列(被別的資料蓋掉一半的不要)。"""
    for m in HEAD.finditer(data):
        try:
            r = record(data, m.start())
        except (IndexError, UnicodeDecodeError):
            continue
        if r and r[NO] and r[NAME] and all(DATE.fullmatch(str(r[k])) for k in (START, END)) and set((r[FOODS] or "").split()) <= set("12345678"):
            yield r


def find(nos=(), sec=15):
    """{編號: 一列}。nos 都讀到了就停,最多掃 sec 秒;nos 空的 = 掃一次,讀得到的全部。"""
    import mumu_mem as M
    from mumu_dev import heap_regions
    from mumu_poop import ensure_root
    p, want, out, t0 = ensure_root(), set(nos), {}, time.time()
    while True:
        for d in M.read_many(p, heap_regions(p)):
            out.update({r[NO]: r for r in rows_in(d) if not want or r[NO] in want})
        if want <= set(out) or time.time() - t0 > sec:
            return out


def row(r):
    """一列 → event_pigs.rows() 的格式;遊戲沒寫明養法 → None。要吃兩種的,最少次數至少兩次。
    more = 圖鑑網站才用的:餵食間距(0 = 58 分)、[小章上限, 大章下限] 公斤、最低行情、到貨提示、登場年月。"""
    import event_new
    if "不明" in (r[HINT] or ""):
        return None
    foods, young = (r[FOODS] or "").split(), int((re.match(r"\d+", r[YOUNG] or "") or "0")[0])
    x = dict(pNo=r[NO], name=r[NAME], rare=r[STAR], color=event_new.YOUNG.get(young, "特別" if young > 723 else ""), eatable="".join(foods),
             eat_times=max(r[TIMES] or 1, len(foods)), graze=r[GRAZE], eatable_time=r[GAP], lifespan=r[HOURS], price=r[PRICE],
             place=(r[PLACE] or "").split())
    since = datetime.datetime.strptime(r[START], "%Y-%m-%d %H:%M:%S") + datetime.timedelta(hours=8)      # 表裡是 UTC
    more = dict(gap=r[GAP] or 0, medal=[round(120 + r[SMALL], 1), round(120 + r[BIG], 1)] if r[SMALL] and r[BIG] else [], low=r[LOW] or 0,
                hint=(r[HINT] or "").strip("。").replace(",", "・").replace("，", "・"), since=f"{since:%Y-%m}" if since.year > 2019 else "")
    return dict(event_new.convert(x), source="table", more=more)


def text(b):
    """「雜糧+素食MIX 共 2 次,不用放牧,10 小時」"""
    return f"{'+'.join(b['foods_zh']) or '不挑食'} 共 {b['eat_times']} 次,{'要' if b['isExer'] else '不用'}放牧,{b['lifespan']:g} 小時"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "money" in sys.argv:
        os.environ["MUMU_DEV"] = "127.0.0.1:16416"
    import mumu_mem
    mumu_mem.FAST = True
    nos = [int(a) for a in sys.argv[1:] if a.isdigit()]
    got = find(nos)
    for no, r in sorted(got.items()):
        b = row(r)
        print(f"#{no} {r[NAME]}★{r[STAR]} {b['color'] or '顏色不明'}:{text(b)},{b['price']}pt" if b else f"#{no} {r[NAME]}:遊戲沒寫明養法")
    if miss := [n for n in nos if n not in got]:
        print(f"現在讀不到:{miss}(小屋裡有這種豬的時候才讀得到)")

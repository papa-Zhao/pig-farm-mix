r"""遊戲換版本後,自動重新找出巡場要用的記憶體位址(2026-12-29)。只讀遊戲記憶體,不碰畫面。

  python game_layout.py [money]            印出現用的位址,重新找一次比比看(不存檔)
  python game_layout.py [money] --learn    重新找並存檔(畫面要在豬豬小屋,而且小屋有豬)

為什麼:小屋的豬、固定物件、飼料是靠「物件開頭的類別位址」認的。遊戲一更新位址就變,巡場會以為小屋沒有豬 → 沒人餵。
怎麼找(不靠任何舊位址):貼圖名 pigNNN_N.png 往前推就是豬的物件 → 父物件 = 小屋圖層,而且圖層的子物件清單裡要有牠
  (放掉的殘留物件不在清單裡)→ 清單裡 tag 10001 以上的 = 固定物件。飼料要等地上有飼料才認得出來(foods_on_ground 會順便學)。
巡場開頭(routine.py)看安裝路徑有沒有變(每次更新都會換):變了才重找,平常不花時間。結果存 game_layout.json,兩台分開。
"""
import collections, json, os, re, struct, sys
from mumu_mem import IS_BLUE, PKG, maps, read, read_many

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "game_layout.json")
WHO = "blue" if IS_BLUE else "money"
# 18.2 版(versionCode 207)。lo~hi = 遊戲主程式(arm64 via houdini)的類別表所在區段;
# pig = 小屋的豬;node = 小屋的固定物件(空調、掃除機…)和睡覺的 Zzz;food = 地上的飼料;
# poop = 便便(2026-12-09 實測:點掉一坨就少一個;更新後認不出來就是 0,有掃除機用不到)
V182 = dict(lo=0x4000229e5000, hi=0x400022ac2000, pig=0x400022a0fad0, node=0x400022a31890, food=0x4000229f11c8, poop=0x400022a05778)
A = dict(V182, app="")                  # 現用的;別的模組直接讀這個 dict,重找後就地更新
TEX_OFF, TAG_OFF, PARENT_OFF, KIDS_OFF = 0x511, 0x1a0, 0x190, 0x178        # 物件裡:貼圖名、tag、父物件、子物件清單
PTR = 0x00FFFFFFFFFFFFFF
PIG_RE = re.compile(rb"pig\d{3}_\d\.png\0")
FIXED_TAG = 10001


def _all():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load():
    a = _all().get(WHO) or {}
    A.update({k: int(v, 16) for k, v in a.items() if k in V182}, app=a.get("app", ""))


def save():
    d = _all()
    d[WHO] = dict({k: hex(A[k]) for k in V182}, app=A["app"])
    tmp = f"{FILE}.{os.getpid()}"
    json.dump(d, open(tmp, "w", encoding="utf-8"), indent=1)
    os.replace(tmp, FILE)


load()


def lib(p):
    """(安裝路徑, 類別表區段開始, 結束)。主程式 = 0x4000… 那裡最大的一塊;後面緊接的唯讀 + 可寫段就是類別表。讀不到 → None。"""
    ms = sorted((s, e, name) for s, e, perm, name in maps(p) if s < 0x500000000000 and f"/{PKG}-" in name)
    if not ms:
        return None
    i = max(range(len(ms)), key=lambda k: ms[k][1] - ms[k][0])
    rest, end = [], ms[i][1]
    for s, e, name in ms[i + 1:]:
        if s - end > 0x100000 or name != ms[i][2]:
            break
        rest.append((s, e))
        end = e
    m = re.search(r"/data/app/(.+?)/[^/]+$", ms[i][2])
    return (m.group(1), rest[0][0], rest[-1][1]) if m and rest else None


def stale(p):
    """遊戲更新過、位址還沒重找 → True。"""
    x = lib(p)
    return bool(x and A["app"] and x[0] != A["app"])


def kids(p, node):
    """子物件的位址(cocos2d 的 children 清單)。"""
    beg, end = (v & PTR for v in struct.unpack("<QQ", read(p, node + KIDS_OFF, 16)))
    if not beg or end <= beg or end - beg > 8 * 400:
        return []
    d = read(p, beg, end - beg)
    return [v & PTR for v in struct.unpack(f"<{len(d) // 8}Q", d[:len(d) // 8 * 8])]


def look(p, addrs):
    """[(位址, 類別, tag, 貼圖名)]"""
    out = []
    for a, d in zip(addrs, read_many(p, [(a, a + 0x530) for a in addrs])):
        if len(d) == 0x530:
            n = d[TEX_OFF - 1]
            name = d[TEX_OFF:TEX_OFF + (n >> 1)] if not n & 1 and n >> 1 < 23 else b""
            out.append((a, struct.unpack_from("<Q", d)[0], struct.unpack_from("<i", d, TAG_OFF)[0], name.decode("ascii", "replace")))
    return out


def learn(p):
    """重新找一次 → 新的位址 dict(food 沒看到是 0);小屋沒有豬、或格式變了找不到 → None。"""
    from mumu_poop import heap_regions
    x = lib(p)
    if not x:
        return None
    app, lo, hi = x
    regs, seen = heap_regions(p), collections.defaultdict(set)
    for (s, _), d in zip(regs, read_many(p, regs)):
        for m in PIG_RE.finditer(d):
            o = m.start() - TEX_OFF
            if o < 0 or (s + o) % 8 or d[m.start() - 1] != (len(m.group(0)) - 1) * 2:
                continue
            vt, up = struct.unpack_from("<Q", d, o)[0], struct.unpack_from("<Q", d, o + PARENT_OFF)[0] & PTR
            if lo <= vt < hi and up:
                seen[up].add(s + o)
    for layer, pigs in sorted(seen.items(), key=lambda kv: -len(kv[1])):
        try:
            all_ = look(p, kids(p, layer))
        except (OSError, struct.error):
            continue
        pig = {vt for a, vt, _, _ in all_ if a in pigs}
        node = collections.Counter(vt for _, vt, tag, name in all_ if tag >= FIXED_TAG and lo <= vt < hi)
        food = {vt for _, vt, _, name in all_ if name.startswith("food")}
        if len(pig) == 1 and node:
            return dict(lo=lo, hi=hi, pig=pig.pop(), node=node.most_common(1)[0][0], food=food.pop() if len(food) == 1 else 0, app=app)
    return None


def learn_food(p, layer):
    """更新後第一次餵食:從圖層的子物件清單認出地上的飼料,記住它的類別 → 類別位址;地上沒有飼料 → 0。"""
    vts = {vt for _, vt, _, name in look(p, kids(p, layer)) if name.startswith("food")}
    if len(vts) == 1:
        A["food"] = vts.pop()
        save()
        return A["food"]
    return 0


def ensure(p):
    """巡場開頭、畫面在小屋時呼叫。沒更新過 → None;更新過 → (找到了?, 說明)。"""
    x = lib(p)
    if not x or x[0] == A["app"]:
        return None
    new = learn(p)
    if not new:
        return False, "遊戲更新過,重新找不到小屋的豬(小屋是空的,或遊戲的資料格式變了;python game_layout.py 可以重試)"
    same = all(new[k] == A[k] for k in ("lo", "hi", "pig", "node"))
    A.update(new, **({"food": A["food"], "poop": A["poop"]} if same else {"poop": 0}))
    save()
    return True, "遊戲更新過,記憶體位址" + ("沒變" if same else "已經重新找到")


def main():
    import mumu_mem, mumu_poop
    sys.stdout.reconfigure(encoding="utf-8")
    mumu_mem.FAST = True
    p = mumu_poop.ensure_root()
    show = lambda a: "、".join(f"{k} {a[k]:#x}" for k in V182 if k in a)
    print("賺錢號" if WHO == "money" else "BLUE", "現用:", show(A), "|", "安裝路徑沒變" if not stale(p) and A["app"] else "還沒對過" if not A["app"] else "遊戲更新過")
    new = learn(p)
    print("重找:", show(new) if new else "找不到(小屋沒有豬、畫面不在小屋,或格式變了)")
    if new:
        print("一樣" if all(new[k] == A[k] for k in ("lo", "hi", "pig", "node")) and new["food"] in (0, A["food"]) else "不一樣")
    if "--learn" in sys.argv:
        print(ensure(p) or "不用重找")
    return 0 if new else 1


if __name__ == "__main__":
    if "money" in sys.argv[1:] and IS_BLUE:
        import subprocess
        sys.exit(subprocess.run([sys.executable, os.path.abspath(__file__), *[x for x in sys.argv[1:] if x != "money"]],
                                env={**os.environ, "MUMU_DEV": "127.0.0.1:16416"}).returncode)
    sys.exit(main())

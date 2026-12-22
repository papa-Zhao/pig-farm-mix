"""出貨售價預估(由 libcocos2dcpp.so 反組譯得出,BLUE 13 筆實測全對)。

用法:
  python ship_price.py 基數 顯示體重kg [--record] [--feeds N]
  python ship_price.py --name 切斯特豬 143.0 --record --feeds 10
程式內:  from ship_price import ship_price;  ship_price(3000, 143.0, record=True, feeds=10)

顯示體重 = 記憶體 pig_data.weight + 120。
2026-12-23 整個函式讀完:沒有活動加成,伺服器回應也不改價;193 筆實際出貨(活動期 94 筆)全部吻合。
halved = pig_data 第 27 欄 isSleep=1(用道具 400 讓豬睡著),基數減半;頭上自然冒 Zzz 的豬 isSleep 是 0,不減價。
"""
import json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def multiplier(w):
    """體重倍率;區間為 (下限, 上限]。"""
    if w <= 125: return 0.6
    steps = [(128, 0.7), (131, 0.8), (133, 0.9), (135, 0.93), (137, 0.96), (139, 0.98), (141, 1.0)]
    for hi, m in steps:
        if w <= hi: return m
    if w <= 199:  # 141 以上每 2kg 加 0.02(141-143=1.02 … 197-199=1.58)
        return round(1.0 + 0.02 * math.ceil((w - 141) / 2), 2)
    if w <= 200: return 1.59
    return 1.6


def ship_price(base, w, record=False, feeds=0, btype=None, halved=False):
    """base=品種基數(maxPrice);w=顯示體重;record=是否刷新該品種體重紀錄;feeds=餵食次數。"""
    if btype == 50: w -= 180
    if halved: base //= 2
    if base < 0 or base >= 100000: base = 0
    p = int(base * multiplier(w))
    if w > 200 and p >= 1: p = int(p + (w - 200) * 10)
    if record: p += 100
    if feeds >= 10: p += 1000
    return p


def base_by_name(name):
    d = json.load(open(os.path.join(HERE, 'pig_about.json'), encoding='utf8'))
    hits = [r for r in d['pigs'] if name in r[1]]
    if not hits: raise SystemExit('找不到品種: ' + name)
    return hits[0][10]


if __name__ == '__main__':
    a = sys.argv[1:]
    flags = {'record': '--record' in a}
    feeds = int(a[a.index('--feeds') + 1]) if '--feeds' in a else 0
    pos = [x for i, x in enumerate(a) if not x.startswith('--') and (i == 0 or a[i - 1] != '--feeds') and (i == 0 or a[i - 1] != '--name')]
    if '--name' in a:
        base = base_by_name(a[a.index('--name') + 1]); w = float(pos[0])
    else:
        base = int(pos[0]); w = float(pos[1])
    print(ship_price(base, w, flags['record'], feeds))

"""從 run*.log 統計:在連續 N 頭的狀態下丟繩,套到的機率。"""
import glob, re, collections

c = collections.defaultdict(lambda: [0, 0])
for f in glob.glob("logs/run*.log"):
    cur = 0
    for line in open(f, encoding="utf-8", errors="ignore"):
        m = re.search(r"套到了!連續 (\d+) 頭", line)
        if m:
            n = int(m.group(1))
            c[(n - 1) // 5 * 5][0] += 1
            c[(n - 1) // 5 * 5][1] += 1
            cur = n
            continue
        m = re.search(r"沒套到,連續數歸零\(剛才連續 (\d+) 頭\)", line)
        if m:
            n = int(m.group(1))
            c[n // 5 * 5][1] += 1
            cur = 0
for k in sorted(c):
    h, n = c[k]
    print(f"丟之前連續 {k:2}~{k + 4:2} 頭: 命中 {h}/{n} = {h / n:.0%}")

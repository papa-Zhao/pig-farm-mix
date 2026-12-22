r"""全球狩獵 5 區實測報告(2026-12-21 使用者:「5 區跑完後回報各區狩獵結果」)。
    python hunt_test_report.py          # 印出並寫 hunt_test_report.md
資料:logs\hunt_auto.log(SINCE 之後、非 --dry 的「BLUE {地區}普通券 開始」那一輪)+ farm_history.md 的「(狩獵){地區}普通券:」行。
hourly.py 在 hunt_test_queue.json 清空時自動呼叫一次。
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SINCE = "12-21 16:40"                  # 佇列放入時間(log 時間格式 MM-DD HH:MM)
REGIONS = ["大洋洲", "亞洲", "歐洲", "日本", "美洲和西印度群島"]
TICKET = "普通"


def runs():
    """{地區: [一輪的 log 行…]}(只取非 dry、SINCE 之後)。"""
    out = {r: [] for r in REGIONS}
    cur = None
    for line in open(os.path.join(HERE, "logs", "hunt_auto.log"), encoding="utf-8", errors="ignore"):
        line = line.rstrip("\n")
        if line[:11] < SINCE:
            continue
        m = re.match(r"\S+ \S+ BLUE (\S+?)" + TICKET + r"券 開始", line)
        if m:
            cur = [line] if m.group(1) in out else None
            if cur is not None:
                out[m.group(1)].append(cur)
            continue
        if cur is not None:
            cur.append(line)
            if "結束(代碼" in line or "需要AI" in line:
                cur = None
    for r in out:
        out[r] = [x for x in out[r] if not any("dry:" in l for l in x)]
    return out


def hist():
    rows = {r: [] for r in REGIONS}
    for line in open(os.path.join(HERE, "farm_history.md"), encoding="utf-8", errors="ignore"):
        m = re.match(r"- 2026-(\d\d-\d\d \d\d:\d\d) \(狩獵\)(\S+?)" + TICKET + r"券:(.*)", line.strip())
        if m and m.group(1) >= SINCE and m.group(2) in rows:
            rows[m.group(2)].append(f"{m.group(1)} {m.group(3)}")
    return rows


def main():
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    R, H = runs(), hist()
    try:
        left = [q["field"] for q in json.load(open(os.path.join(HERE, "hunt_test_queue.json"), encoding="utf-8-sig"))]
    except (OSError, ValueError):
        left = []
    lines = ["# 全球狩獵實測報告(普通券,BLUE)", ""]
    lines.append(f"- 佇列還剩:{'、'.join(left) or '無(5 區都跑過)'}")
    lines.append("")
    for r in REGIONS:
        lines.append(f"## {r}")
        if not R[r] and not H[r]:
            lines.append("- 還沒跑")
            lines.append("")
            continue
        for h in H[r]:
            lines.append(f"- 結果:{h}")
        for run in R[r]:
            for l in run:
                if any(k in l for k in ("全球狩獵:", "繩:", "留:", "放生:", "沒抓到", "認不得", "看影片", "結束(代碼", "需要AI", "買 NORMAL", "進貨後")):
                    lines.append("  - " + l)
        lines.append("")
    text = "\n".join(lines)
    open(os.path.join(HERE, "hunt_test_report.md"), "w", encoding="utf-8").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()

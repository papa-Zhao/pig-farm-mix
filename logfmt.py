r"""自動巡場 log 排版(2026-12-16 使用者要求):一次巡場跑完後,把那一則分段整理。
只搬動和對齊,不刪內容。hourly.py 收尾時呼叫 tidy_last();手動重排整個檔:python logfmt.py logs\hourly_auto.log
別的程式會讀這幾樣,改格式時要保留:「===== 」開頭行、行首的 MODE= / 已呼叫 wake_ai / 另一台停擺(daily_prep.py)、
「現況:」下一行起連續的「  no…」豬列,名字★N 在前、預計時間在後(account_state.py)。"""
import re
import sys
import unicodedata

PIG = re.compile(r"^  no(\d+) ([♀♂]) (.+?★\d) p(\d+) (疫苗.) \((-?\d+,-?\d+)\) (\S+) 餵(\d+/\d+) (\S+)"
                 r" (【可出貨】|預計\S+ \S+)( 睡覺中)?$")
ORDER = ["狀態", "需要處理", "出貨", "餵食", "本次處理", "小屋豬", "進貨與狩獵", "畫面處理", "其他"]


def pad(s, width):
    w = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)
    return s + " " * max(0, width - w)


def pig_row(line):
    m = PIG.match(line)
    if not m:
        return line
    no, sex, name, kind, vac, xy, picky, fed, eat, grown, sleep = m.groups()
    return (f"  no{no} {sex} {pad(name, 30)} {pad(grown, 15)}  {pad('餵' + fed, 6)} {pad(eat, 12)}"
            f"  {pad(picky, 8)} {vac}  {pad((sleep or '').strip(), 6)}  p{kind} ({xy})")


def format_run(block):
    """一則(從 ===== 開頭)→ 排版後的文字。已排版過的原樣回傳。"""
    lines = [x.rstrip() for x in block.rstrip().splitlines()]
    if not lines or any(x.startswith("【") for x in lines):
        return block.rstrip() + "\n"
    head, sec, status, tail = lines[0], {k: [] for k in ORDER}, [], []
    cur = None                                  # 目前在多行段落裡:小屋豬 / 進貨與狩獵
    for x in lines[1:]:
        if x.startswith(("MODE=", "已呼叫 wake_ai", "另一台停擺", "結果:")):
            tail.append(x)
            cur = None
        elif cur == "小屋豬" and x.startswith("  no"):
            sec[cur].append(pig_row(x))
        elif cur == "進貨與狩獵" and x.startswith((" ", "────", "狩獵")):
            sec[cur].append(x)
        else:
            cur = None
            if x == "現況:":
                cur = "小屋豬"
                sec[cur].append(x)
            elif x.startswith(("進貨順序", "狩獵", "進貨排序")):
                cur = "進貨與狩獵"
                sec[cur].append(x)
            elif m := re.match(r"\d\d:\d\d \S+ (小屋 \d+ 頭.*)$", x):
                status.append(m.group(1))
            elif x.startswith(("放牧場 ", "點數 ")) and not x.startswith("點數少了"):
                if x.startswith("點數 "):          # breed.py 收尾會再印一次 → 只留最後讀到的
                    status = [y for y in status if not y.startswith("點數 ")]
                status.append(x)
            elif x.startswith(("出貨後", "點數少了")):
                sec["狀態"].append("  " + x)
            elif x.startswith(("出貨", "廣場出貨")):
                sec["出貨"].append("  " + re.sub(r"^出貨 ", "", x))
            elif x.startswith("餵"):
                sec["餵食"].append("  " + re.sub(r"^餵 ", "", x))
            elif x.startswith("需要AI"):
                sec["需要處理"].append("  " + x)
            elif x.startswith(("自動:", "清便便:", "保留配種用")):
                sec["本次處理"].append("  " + re.sub(r"^自動:", "", x))
            elif re.match(r"\d\d-\d\d \d\d:\d\d:\d\d ", x):
                sec["畫面處理"].append("  " + x[6:])
            elif x:
                sec["其他"].append(x)
    if status:
        sec["狀態"].insert(0, "  " + "・".join(status))
    out = [head]
    for k in ORDER:
        if sec[k]:
            out += ["", f"【{k}】"] + sec[k]
    if tail:
        out += [""] + tail
    return "\n".join(out) + "\n"


def tidy(path, last_only=False):
    """重排 log 檔(last_only:只排最後一則)。"""
    text = open(path, encoding="utf-8", errors="replace").read()
    runs = [x for x in re.split(r"(?m)^(?====== )", text) if x.startswith("===== ")]
    if not runs:
        return
    start = len(runs) - 1 if last_only else 0
    runs[start:] = [format_run(x) for x in runs[start:]]
    runs = [x.rstrip() + "\n\n" for x in runs]
    open(path, "w", encoding="utf-8").write("".join(runs))


if __name__ == "__main__":
    tidy(sys.argv[1])

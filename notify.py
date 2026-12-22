"""背景用 Claude CLI(Haiku)在 Google 行事曆建一個通知事件,手機會跳提醒(2026-12-14)。
routine.py 把母豬放進豬豬廣場後呼叫;標題/內文由呼叫端寫好,AI 只負責原樣建事件。

用法:  python notify.py --title "🐷 BLUE|…" --html "<b>…</b><br>…"   (立刻返回,背景送出)
       python notify.py --test                                       (測一次)
沒建成功 → 電腦跳視窗,並記到 notify_pending_ai.json,下次 wake_ai.py 叫醒成功時一併補發。
"""
import argparse, ctypes, datetime, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
CLAUDE = os.path.join(os.environ["USERPROFILE"], ".local", "bin", "claude.exe")
MODEL = "claude-haiku-5-5"
ALLOWED = ["ToolSearch", "mcp__claude_ai_Google_Calendar__create_event"]
OK_MARK = "NOTIFY=OK"
PEND = os.path.join(HERE, "notify_pending_ai.json")     # 與 wake_ai.py(BLUE)共用
LOG = os.path.join(HERE, "logs", "notify.log")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def send(title, html):
    """不等結果:另開背景的自己(--run)去跑 claude。"""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    cmd = [sys.executable, os.path.abspath(__file__), "--run", "--title", title, "--html", html]
    with open(LOG, "a", encoding="utf-8") as log:
        subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.DEVNULL, stderr=log,
                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def run(title, html):
    now = datetime.datetime.now().astimezone()
    t0, t1 = now + datetime.timedelta(minutes=2), now + datetime.timedelta(minutes=7)
    text = ("只做一件事,不要讀檔、不要執行指令:用 Google 行事曆的 create_event 在主要行事曆建一個事件。"
            f"startTime = {t0.isoformat(timespec='seconds')},endTime = {t1.isoformat(timespec='seconds')},"
            "overrideReminders=[{method:'popup',minutes:0}],notificationLevel='NONE',不加任何邀請對象。"
            f"summary 一字不改用這段:{title}\n"
            f"description 一字不改用這段 HTML:{html}\n"
            f"事件建立成功後,回覆的最後一行單獨寫 {OK_MARK};沒成功就不要寫。")
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} 通知:{title}\n")
        log.flush()
        try:
            r = subprocess.run([CLAUDE, "-p", text, "--model", MODEL, "--permission-mode", "dontAsk",
                                "--allowedTools", *ALLOWED], cwd=HERE, capture_output=True,
                               stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=10 * 60)
            out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
            ok = r.returncode == 0 and OK_MARK in out
        except (OSError, subprocess.TimeoutExpired) as e:
            out, ok = str(e), False
        log.write(out.strip() + "\n")
        if ok:
            return 0
        log.write("===== 通知沒送出\n")
    try:
        pend = json.load(open(PEND, encoding="utf-8"))
    except (OSError, ValueError):
        pend = []
    json.dump((pend + [f"{time.strftime('%m/%d %H:%M')} 沒送出的通知「{title}」"])[-10:],
              open(PEND, "w", encoding="utf-8"), ensure_ascii=False)
    ctypes.windll.user32.MessageBoxW(0, f"{title}\n\n行事曆通知沒送出,詳情看 logs\\notify.log",
                                     "養豬場通知", 0x30 | 0x40000)
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="")
    ap.add_argument("--html", default="")
    ap.add_argument("--run", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.test:
        return run("🐷 BLUE|通知測試(放進廣場通知)", "<b>這是 notify.py 的測試</b><br>收到代表放進廣場的通知可以送到手機。")
    if a.run:
        return run(a.title, a.html)
    send(a.title, a.html)
    return 0


if __name__ == "__main__":
    sys.exit(main())

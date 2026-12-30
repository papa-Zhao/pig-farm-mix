"""背景用 Claude CLI(Haiku)在 Google 行事曆建一個通知事件,手機會跳提醒(2026-12-14)。
routine.py 把母豬放進豬豬廣場後呼叫;標題/內文由呼叫端寫好,AI 只負責原樣建事件。

用法:  python notify.py --title "🐷 BLUE|…" --html "<b>…</b><br>…"   (立刻返回,背景送出)
       python notify.py --test                                       (測一次)
沒建成功 → 再試一次;還是不行 → 電腦跳視窗,並記到 notify_pending_ai.json,下次 wake_ai.py 叫醒成功時一併補發。
--until <時間戳>:過了這個時間就沒用的通知(拍賣截止)→ 不補發,視窗到時間自己關。
2026-12-28:內文是 HTML,Haiku 有時多寫一個 </description>,把排在後面的開始時間或提醒設定吃進內文(12-28 有 1 次沒建成、1 次手機不會響)
  → 規定 description 放最後;成不成功看 create_event 真正的參數和結果,不看 AI 自己說的。
"""
import argparse, ctypes, datetime, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
CLAUDE = os.path.join(os.environ["USERPROFILE"], ".local", "bin", "claude.exe")
MODEL = "claude-haiku-5-5"
ALLOWED = ["ToolSearch", "mcp__claude_ai_Google_Calendar__create_event"]
TOOL = "create_event"
TRIES = 2
PEND = os.path.join(HERE, "notify_pending_ai.json")     # 與 wake_ai.py(BLUE)共用
LOG = os.path.join(HERE, "logs", "notify.log")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def send(title, html, until=0):
    """不等結果:另開背景的自己(--run)去跑 claude。until:過了這個時間(時間戳)就不用送了。"""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    cmd = [sys.executable, os.path.abspath(__file__), "--run", "--title", title, "--html", html, "--until", str(int(until))]
    with open(LOG, "a", encoding="utf-8") as log:
        subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.DEVNULL, stderr=log,
                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def args_for(title, html):
    """create_event 的參數;description 一定放最後(見檔頭 2026-12-28)。"""
    now = datetime.datetime.now().astimezone()
    at = lambda m: (now + datetime.timedelta(minutes=m)).isoformat(timespec="seconds")
    return dict(summary=title, startTime=at(2), endTime=at(7), overrideReminders=[dict(method="popup", minutes=0)],
                notificationLevel="NONE", description=html)


def made(stream):
    """claude 的 stream-json 輸出 → (事件建好而且手機會響?, 給 log 看的一行)。"""
    calls, why, said = {}, "AI 沒有呼叫 create_event", ""
    for ln in stream.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if e.get("type") == "result":
            said = str(e.get("result") or "")[:300]
        c = (e.get("message") or {}).get("content")
        for x in c if isinstance(c, list) else []:
            if x.get("type") == "tool_use" and x.get("name", "").endswith(TOOL):
                calls[x["id"]] = x.get("input") or {}
            elif x.get("type") == "tool_result" and x.get("tool_use_id") in calls:
                back = json.dumps(x.get("content"), ensure_ascii=False)
                if x.get("is_error") or "confirmed" not in back:
                    why = "建立失敗:" + back[:200]
                elif not calls[x["tool_use_id"]].get("overrideReminders"):
                    why = "事件建好了,但提醒設定被吃進內文,手機不會響"
                else:
                    return True, "已建立"
    return False, f"{why}(AI 說:{said})" if said else why


def attempt(title, html):
    text = ("只做一件事,不要讀檔、不要執行指令:呼叫 Google 行事曆的 create_event 一次,在主要行事曆建一個事件,不加邀請對象。"
            "參數用下面這個 JSON,值一字不改,順序也照這樣(description 放最後一個;它的值是 HTML,寫到最後一個字就結束,後面不要再加任何標記)。"
            "建好就回覆「好了」。\n" + json.dumps(args_for(title, html), ensure_ascii=False))
    try:
        r = subprocess.run([CLAUDE, "-p", text, "--model", MODEL, "--permission-mode", "dontAsk", "--output-format", "stream-json",
                            "--verbose", "--allowedTools", *ALLOWED], cwd=HERE, capture_output=True,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=5 * 60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:200]
    ok, why = made(r.stdout.decode("utf-8", "replace"))
    err = r.stderr.decode("utf-8", "replace").strip()
    return ok, why + (f"\n{err[-400:]}" if err else "")


def run(title, html, until=0):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    gone = lambda: until and time.time() > until
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} 通知:{title}\n")
        for i in range(1, TRIES + 1):
            log.flush()
            ok, why = attempt(title, html)
            log.write(f"第 {i} 次:{why}\n")
            if ok:
                return 0
            if gone():
                break
        log.write("===== 通知沒送出\n")
    if gone():
        return 1
    if not until:                               # 有期限的(拍賣)之後補發也沒用
        try:
            pend = json.load(open(PEND, encoding="utf-8"))
        except (OSError, ValueError):
            pend = []
        json.dump((pend + [f"{time.strftime('%m/%d %H:%M')} 沒送出的通知「{title}」"])[-10:],
                  open(PEND, "w", encoding="utf-8"), ensure_ascii=False)
    msg = f"{title}\n\n行事曆通知沒送出,詳情看 logs\\notify.log"
    ms = int((until - time.time()) * 1000) if until else 0xFFFFFFFF      # 有期限的到時間自己關,不會留一堆過期的視窗
    # ctypes.windll.user32.MessageBoxTimeoutW(0, msg, "養豬場通知", 0x30 | 0x40000, 0, ms) # claude額度到時不想一直跳通知出來
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="")
    ap.add_argument("--html", default="")
    ap.add_argument("--until", type=float, default=0)
    ap.add_argument("--run", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.test:
        return run("🐷 BLUE|通知測試(放進廣場通知)", "<b>這是 notify.py 的測試</b><br>收到代表放進廣場的通知可以送到手機。")
    if a.run:
        return run(a.title, a.html, a.until)
    send(a.title, a.html, a.until)
    return 0


if __name__ == "__main__":
    sys.exit(main())

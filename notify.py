"""傳通知到使用者的手機:Telegram 機器人(2026-12-31 起;之前是叫 Claude Haiku 建 Google 日曆事件,額度用完就送不出去)。不用 AI。

用法:  python notify.py --title "🐷 BLUE|…" --html "<b>…</b><br>…"   (立刻返回,背景送出)
       python notify.py --test                                       (測一次)
內文是簡單的 HTML(<b> <i> <br> <ul><li>),to_text() 轉成 Telegram 收的樣子;Telegram 說格式不對就改傳純文字。
沒送成 → 隔一下再試,共 TRIES 次;還是不行 → 記到 notify_pending_ai.json,下次有通知送成時一併補發。
--until <時間戳>:過了這個時間就沒用的通知(拍賣截止)→ 不補發。
機器人的 token 和聊天室編號在 %USERPROFILE%\\.pigfarm(telegram_token.txt、telegram_chat.txt),不在這個公開的 repo 裡,也不能印出來或寫進 log。
"""
import argparse, html as H, json, os, re, ssl, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = os.path.join(os.path.expanduser("~"), ".pigfarm")
TRIES, WAIT = 4, (5, 30, 120)               # 秒:第幾次失敗後等多久
LIMIT = 4000                                # Telegram 一則最多 4096 字
PEND = os.path.join(HERE, "notify_pending_ai.json")
LOG = os.path.join(HERE, "logs", "notify.log")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def send(title, html, until=0):
    """不等結果:另開背景的自己(--run)去送。until:過了這個時間(時間戳)就不用送了。"""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    cmd = [sys.executable, os.path.abspath(__file__), "--run", "--title", title, "--html", html, "--until", str(int(until))]
    with open(LOG, "a", encoding="utf-8") as log:
        subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.DEVNULL, stderr=log,
                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def to_text(html):
    """我們的 HTML → Telegram 的 HTML:只留 <b> <i> <code>,換行用真的換行,其他標記拿掉,單獨的 < > & 轉成文字。"""
    s = re.sub(r"\s*\n\s*", " ", html.strip())
    s = re.sub(r"<br\s*/?>|</li>|</p>|</?ul>", "\n", s)
    s = re.sub(r"<li>\s*", "• ", s)
    out = []
    for x in re.split(r"(</?[a-zA-Z][^<>]*>)", s):
        if re.fullmatch(r"</?(b|i|code)>", x):
            out.append(x)
        elif not re.fullmatch(r"</?[a-zA-Z][^<>]*>", x):
            out.append(H.escape(H.unescape(x), quote=False))
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def plain(text):
    return H.unescape(re.sub(r"</?(b|i|code)>", "", text))


def post(text, mode):
    """呼叫 sendMessage 一次 → (成功?, HTTP 代碼, 說明)。說明裡不會有 token。"""
    token, chat = (open(os.path.join(KEYS, x), encoding="utf-8-sig").read().strip() for x in ("telegram_token.txt", "telegram_chat.txt"))
    data = {"chat_id": chat, "text": text, **({"parse_mode": mode} if mode else {})}
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", urllib.parse.urlencode(data).encode(), timeout=30) as r:
            return bool(json.load(r).get("ok")), 200, "已送出"
    except urllib.error.HTTPError as e:
        try:
            return False, e.code, str(json.load(e).get("description"))[:200]
        except ValueError:
            return False, e.code, f"HTTP {e.code}"
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLCertVerificationError):
            # 12-31 遇過:Windows 還沒下載這張根憑證,Python 就驗不過;curl.exe 連一次,Windows 會自己補上 → 下次重試就好
            subprocess.run(["curl.exe", "-s", "-o", "NUL", "--max-time", "20", "https://api.telegram.org/"], creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        return False, 0, f"連不上:{str(e.reason)[:150]}"


def attempt(title, html):
    """送一次 → (成功?, 給 log 看的一行)。"""
    text = f"<b>{H.escape(title, quote=False)}</b>\n\n{to_text(html)}"
    try:
        if len(text) > LIMIT:                   # 切斷可能剛好切在標記中間 → 改純文字
            return post(plain(text)[:LIMIT] + "…", None)[::2]
        ok, code, why = post(text, "HTML")
        if code == 400:
            ok, code, why2 = post(plain(text), None)
            why = f"{why2}(改傳純文字:{why})"
        return ok, why
    except (OSError, ValueError) as e:          # 金鑰檔不見、逾時、回傳的不是 JSON
        return False, f"{type(e).__name__} {getattr(e, 'strerror', None) or ''}".strip()


def pending():
    try:
        return json.load(open(PEND, encoding="utf-8"))
    except (OSError, ValueError):
        return []


def run(title, html, until=0):
    """送出並等結果:0 = 送成。"""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    gone = lambda: until and time.time() > until
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} 通知:{title}\n")
        for i in range(1, TRIES + 1):
            ok, why = attempt(title, html)
            log.write(f"第 {i} 次:{why}\n")
            log.flush()
            if ok:
                old = pending()
                if old and attempt("⚠️ 之前沒送出的通知", "<br><br>".join(old))[0]:
                    os.remove(PEND)
                    log.write(f"補發 {len(old)} 則\n")
                return 0
            if gone():
                break
            if i < TRIES:
                time.sleep(WAIT[i - 1])
        log.write("===== 通知沒送出\n")
    if not until:                               # 有期限的(拍賣)之後補發也沒用
        json.dump((pending() + [f"<b>{time.strftime('%m/%d %H:%M')} {H.escape(title, quote=False)}</b><br>{html}"])[-10:],
                  open(PEND, "w", encoding="utf-8"), ensure_ascii=False)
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
        return run("🐷 通知測試", "<b>這是 notify.py 的測試</b><br>收到代表通知可以送到手機。")
    if a.run:
        return run(a.title, a.html, a.until)
    send(a.title, a.html, a.until)
    return 0


if __name__ == "__main__":
    sys.exit(main())

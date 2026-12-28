r"""程式自己會改的「資料檔」自動 commit + push(2026-12-28)。日報最後一步跑。

  python repo_sync.py          有改就存上去;沒改就什麼都不做
  python repo_sync.py --dry    只印會存什麼

為什麼:12-28 日報加了新活動豬 #1221,改到的 event_pigs_web.json 和圖鑑網站備份沒人存,GitHub 上一直是舊的。
只存下面 DATA 列的檔;程式和文件不碰(可能有人正改到一半)。
repo 是公開的:新增的內容裡有 email、內網 IP、或 local_ids.json 裡的個人 ID → 不存,印「需要AI」。不會強制 push。
"""
import json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = ("event_pigs_web.json", "strategy.json", "breed_keep.json", "game_guard.json", "圖鑑網站/index.html", "圖鑑網站/v3.html",
        "templates/mission_reward/")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SECRET = [("email", r"[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+(?:\.[\w-]+)+"),
          ("內網 IP", r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")]


def git(*a, check=True):
    r = subprocess.run(["git", "-c", "core.quotepath=off", *a], cwd=HERE, capture_output=True, stdin=subprocess.DEVNULL,
                       creationflags=NO_WINDOW, timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    out = r.stdout.decode("utf-8", "replace")
    if check and r.returncode:
        raise RuntimeError(f"git {a[0]}:{(r.stderr.decode('utf-8', 'replace') or out).strip()[-200:]}")
    return out


def private():
    """local_ids.json 的值(短的不比,會誤中)。"""
    try:
        d = json.load(open(os.path.join(HERE, "local_ids.json"), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    return [str(v) for v in d.values() if isinstance(v, (str, int)) and len(str(v)) >= 6]


def leaks(files):
    """要存的檔裡不該公開的東西 [說明]。文字檔看這次新增的行,新檔看全部。"""
    out, ids = [], private()
    for f in files:
        if f.endswith(".png"):
            continue
        new = not git("ls-files", "--", f).strip()
        text = open(os.path.join(HERE, f), encoding="utf-8", errors="replace").read() if new else \
            "\n".join(x[1:] for x in git("diff", "HEAD", "-U0", "--", f).splitlines() if x.startswith("+") and not x.startswith("+++"))
        out += [f"{f} 有{what}" for what, rx in SECRET if re.search(rx, text)]
        out += [f"{f} 有 local_ids.json 裡的個人 ID"] if any(v in text for v in ids) else []
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if git("rev-parse", "--abbrev-ref", "HEAD").strip() != "main" or git("diff", "--cached", "--name-only").strip():
        print("需要AI:不在 main 分支,或有人已經 git add 到一半,資料檔沒有存")
        return 1
    files = [x[3:].strip('"') for x in git("status", "--porcelain", "-uall").splitlines()]
    files = [f for f in files if f.startswith(DATA) and os.path.exists(os.path.join(HERE, f))]
    if bad := leaks(files):
        print("需要AI:資料檔沒有存上 GitHub(公開的),先拿掉這些:" + "、".join(bad))
        return 1
    if "--dry" in sys.argv:
        print("會存:" + ("、".join(files) or "沒有"))
        return 0
    if files:
        git("add", "--", *files)
        git("commit", "-m", f"資料檔自動存檔 {time.strftime('%m-%d')}:{'、'.join(files)}", "--", *files)
    ahead = git("rev-list", "--count", "origin/main..main").strip()
    if ahead != "0":
        git("push", "origin", "main")
    print((f"已存上 GitHub:{'、'.join(files)}" if files else "資料檔沒有改") + (f"(push {ahead} 個 commit)" if ahead != "0" else ""))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"需要AI:資料檔沒有存上 GitHub:{str(e)[:300]}(明天會再試)")
        sys.exit(1)

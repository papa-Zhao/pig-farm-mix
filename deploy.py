r"""改程式的固定流程(2026-12-28):養豬場資料夾就是正在跑的程式,改到一半被巡場載入會新舊混用而出錯。
所以在副本改、測好,再趁兩台都沒在巡場時一次換完。

  python deploy.py new 副本資料夾     做一份副本(git 追蹤的檔 + 根目錄的 json 紀錄檔),在那裡改和測
  python deploy.py diff 副本資料夾    列出副本改了哪些檔
  python deploy.py go 副本資料夾      副本先跑 selftest.py → 等兩台都閒著(最多 45 分鐘)→ 拿住兩個 lock → 一次換完
                                      (做副本之後原本的檔又被別人改過 → 不換,列出來)
換上線只複製程式、文件、範本(git 追蹤的,加上副本裡新增的 .py / .md / .ps1);紀錄檔(farm_state.json 之類)不會被副本的舊資料蓋掉。
"""
import hashlib, json, os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gamelock  # noqa: E402

BASE = ".deploy_base.json"                                      # 副本裡:做副本當時每個檔的雜湊
LOCKS = [os.path.join(HERE, x) for x in ("busy.lock", "busy_money.lock")]
TEXT = "更新程式(自動)"                                         # 巡場看到會等(hourly.AUTO_WAIT)
AUTO_DATA = {"event_pigs_web.json"}                             # 追蹤中但程式自己會改的紀錄
WAIT_MIN = 45


def git(*a):
    r = subprocess.run(["git", "-c", "core.quotepath=off", *a], cwd=HERE, capture_output=True, text=True, encoding="utf-8")
    return r.stdout


def tracked():
    return [x for x in git("ls-files").splitlines() if x and x not in AUTO_DATA]


def sha(path):
    try:
        return hashlib.sha1(open(path, "rb").read()).hexdigest()
    except OSError:
        return None


def new(copy):
    os.makedirs(copy, exist_ok=True)
    if os.listdir(copy):
        sys.exit("這個資料夾不是空的,換一個")
    files = tracked()
    for f in files + sorted(AUTO_DATA) + [x for x in os.listdir(HERE) if x.endswith(".json") and x not in files]:
        if os.path.exists(os.path.join(HERE, f)):
            os.makedirs(os.path.dirname(os.path.join(copy, f)) or copy, exist_ok=True)
            shutil.copy2(os.path.join(HERE, f), os.path.join(copy, f))
    os.makedirs(os.path.join(copy, "logs"), exist_ok=True)
    json.dump({f: sha(os.path.join(HERE, f)) for f in files}, open(os.path.join(copy, BASE), "w", encoding="utf-8"), ensure_ascii=False)
    print(f"副本做好了:{copy}({len(files)} 個檔)。改完 → python deploy.py go {copy}")


def changed(copy):
    """[(檔, 原本被別人改過?)]"""
    try:
        base = json.load(open(os.path.join(copy, BASE), encoding="utf-8"))
    except (OSError, ValueError):
        sys.exit("副本裡沒有 .deploy_base.json,要用 deploy.py new 做副本")
    files = set(tracked()) | {x for x in os.listdir(copy) if x.endswith((".py", ".md", ".ps1")) and x not in ("account_state.md", "farm_history.md", "money_history.md")}
    out = []
    for f in sorted(files):
        mine, live = sha(os.path.join(copy, f)), sha(os.path.join(HERE, f))
        if mine and mine != live and mine != base.get(f):
            out.append((f, live != base.get(f)))
    return out


def go(copy):
    todo = changed(copy)
    clash = [f for f, other in todo if other]
    if clash:
        sys.exit("做副本之後這些檔被別人改過,先把兩邊的修改合起來:" + "、".join(clash))
    if not todo:
        return print("副本和現在一樣,沒有要換的")
    tested = {f: sha(os.path.join(copy, f)) for f, _ in todo}
    r = subprocess.run([sys.executable, "selftest.py"], cwd=copy)
    if r.returncode != 0:
        sys.exit("副本的 selftest.py 沒過,不換")
    held, t0 = [], time.time()
    try:
        while len(held) < len(LOCKS):                           # 兩個一起拿;只拿到一個就先還,不讓另一台乾等
            lock = LOCKS[len(held)]
            who = gamelock.take(lock, TEXT)
            if who is None:
                held.append(lock)
                continue
            while held:
                gamelock.drop(held.pop(), TEXT)
            if time.time() - t0 > WAIT_MIN * 60:
                sys.exit(f"等了 {WAIT_MIN} 分鐘,{os.path.basename(lock)} 一直被「{who}」占著,沒有換")
            time.sleep(4)
        clash = [f for f, other in changed(copy) if other]      # 等的時候又被改了?
        if clash:
            sys.exit("等待時這些檔被別人改過,沒有換:" + "、".join(clash))
        if tested != {f: sha(os.path.join(copy, f)) for f, _ in changed(copy)}:
            sys.exit("等待時副本又被改過,那些還沒測,沒有換;再跑一次 go")
        for f, _ in todo:
            to = os.path.join(HERE, f)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(os.path.join(copy, f), to + ".tmp")
        for f, _ in todo:
            os.replace(os.path.join(HERE, f) + ".tmp", os.path.join(HERE, f))
        base = json.load(open(os.path.join(copy, BASE), encoding="utf-8"))           # 同一份副本可以接著改、再換一次
        base.update({f: sha(os.path.join(HERE, f)) for f, _ in todo})
        json.dump(base, open(os.path.join(copy, BASE), "w", encoding="utf-8"), ensure_ascii=False)
    finally:
        for lock in held:
            gamelock.drop(lock, TEXT)
    print(f"{time.strftime('%H:%M:%S')} 換好 {len(todo)} 個檔:" + "、".join(f for f, _ in todo) + "\n接著:看下一輪巡場的 logs、git commit + push")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 3 or sys.argv[1] not in ("new", "diff", "go"):
        sys.exit(__doc__)
    where = os.path.abspath(sys.argv[2])
    if sys.argv[1] == "diff":
        for f, other in changed(where):
            print(f + ("(做副本之後原本的檔被別人改過)" if other else ""))
    else:
        {"new": new, "go": go}[sys.argv[1]](where)

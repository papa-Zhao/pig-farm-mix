"""便便掃除機檢查(2026-12-14 起取代清便便程式 clean.py),由工作排程器每 5 分鐘跑一次。
順便(都不碰畫面):活動快結束時多叫一輪巡場(last_round)、活動開始前一天通知使用者(tell_user)。
用法: python sweeper.py [money]
流程:讀記憶體看小屋有沒有掃除機節點(tag 198,唯讀、不碰畫面)→ 在就結束;
      不在 → 遊戲沒人用才動手:equip.py --item 掃除機(開商店、確認視窗、買 1000pt、驗扣點)。
      遊戲被巡場/狩獵佔用(busy.lock 30 分內)就這輪跳過,下輪再看。
log:logs\\sweeper.log(money 是 sweeper_money.log)。買了、需要AI、買失敗才多印一行重點。
"""
import datetime, os, subprocess, sys, time

# pythonw 沒有主控台,直接叫 adb 會每次閃一個黑視窗:讓所有子程序預設不開視窗(2026-12-14)
_popen_init = subprocess.Popen.__init__
def _no_window_init(self, *a, **k):
    k["creationflags"] = k.get("creationflags", 0) | 0x08000000
    _popen_init(self, *a, **k)
subprocess.Popen.__init__ = _no_window_init

HERE = os.path.dirname(os.path.abspath(__file__))
MONEY = "money" in sys.argv[1:]
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
if sys.stdout is not None:      # pythonw(排程用,不跳黑視窗)沒有 stdout
    sys.stdout.reconfigure(encoding="utf-8")
os.chdir(HERE)
LOCK = os.path.join(HERE, "busy_money.lock" if MONEY else "busy.lock")
LOCK_TEXT = "掃除機檢查(自動)"
LOG = os.path.join(HERE, "logs", "sweeper_money.log" if MONEY else "sweeper.log")
PY = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Python312", "python.exe")
KEEP = 500                      # 買完至少留的點數(跟巡場買空調一樣)
TASK = "養豬場 賺錢號 自動巡場" if MONEY else "養豬場 BLUE 自動巡場"      # 工作排程器裡的名字
LAST = (12, 22)                 # 活動結束前幾分鐘之間多巡一輪


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = f"{time.strftime('%m-%d %H:%M:%S')} {msg}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def last_round(now=None):
    """期間限定狩獵場、要報名的活動都在 12:00 結束,平常排的最後一輪離結束太近(BLUE 11:50、賺錢號 11:58)→ 結束前約 20 分鐘多巡一輪(2027-01-01)。
    一場只叫一次;遊戲有人在用就 5 分鐘後再看。回傳有沒有叫。"""
    import event_board, gamelock
    now, acc = now or datetime.datetime.now(), "money" if MONEY else "blue"
    end = event_board.closing(now)
    if not end or not LAST[0] <= (end - now).total_seconds() / 60 < LAST[1]:
        return False
    s, key = event_board.load().get(acc, {}), end.strftime(event_board.FMT)
    if s.get("last_round") == key or gamelock.owner(LOCK):
        return False
    r = subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True, timeout=30)
    log(f"活動 {key[5:]} 結束,多巡最後一輪" + ("" if r.returncode == 0 else f":沒叫成(代碼 {r.returncode})"))
    if r.returncode == 0:
        event_board.save(acc, dict(s, last_round=key))
    return r.returncode == 0


def tell_user():
    """活動開始前一天用 Telegram 通知使用者(2027-01-01)。兩個帳號的活動一樣 → 只有 BLUE 這支傳。"""
    if not MONEY:
        import event_tell
        for x in event_tell.tell():
            log(f"通知使用者:{x}")


def main():
    for job, what in ((last_round, "最後一輪沒叫成"), (tell_user, "活動通知沒傳成")):
        try:
            job()
        except Exception as e:  # noqa: BLE001  不影響掃除機檢查
            log(f"{what}:{str(e)[:100]}")
    import mumu_mem, mumu_poop
    mumu_mem.FAST = True        # 每 5 分鐘讀一次,讀快一點少佔模擬器(8 秒 → 2 秒)
    try:
        node = mumu_poop.pen_node(mumu_poop.SWEEPER_TAG)
    except Exception as e:      # noqa: BLE001
        log(f"讀記憶體失敗:{e}")
        return 0
    if node is None:
        log("找不到小屋圖層(沒豬沒便便?),跳過")
        return 0
    if node:
        log("掃除機正常")
        try:                     # 2026-12-22:正常一次就把「沒看到但商店說已設置」的連續次數歸零(見 equip.py LOOK_AI)
            import soft_retry
            if "look:掃除機" in soft_retry._load():
                soft_retry.bump("look:掃除機", reset=True)
        except Exception:        # noqa: BLE001
            pass
        return 0
    import gamelock
    if gamelock.take(LOCK, LOCK_TEXT):       # 巡場 / 狩獵看到這個 lock 會等
        log("掃除機不在,但遊戲使用中,下輪再處理")
        return 0
    try:
        args = [PY, "equip.py"] + (["money"] if MONEY else []) + ["--item", "掃除機", "--keep", str(KEEP)]
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, cwd=HERE,
                           creationflags=0x08000000)        # CREATE_NO_WINDOW
        out = (r.stdout + r.stderr).strip()
        log("掃除機不在 → equip.py 結束代碼 %d:%s" % (r.returncode, " | ".join(out.splitlines()[-3:])))
        return r.returncode
    finally:
        gamelock.drop(LOCK, LOCK_TEXT)


if __name__ == "__main__":
    sys.exit(main())

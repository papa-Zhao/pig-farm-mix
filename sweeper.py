"""便便掃除機檢查(2026-12-14 起取代清便便程式 clean.py),由工作排程器每 5 分鐘跑一次。
用法: python sweeper.py [money]
流程:讀記憶體看小屋有沒有掃除機節點(tag 198,唯讀、不碰畫面)→ 在就結束;
      不在 → 遊戲沒人用才動手:equip.py --item 掃除機(開商店、確認視窗、買 1000pt、驗扣點)。
      遊戲被巡場/狩獵佔用(busy.lock 30 分內)就這輪跳過,下輪再看。
log:logs\\sweeper.log(money 是 sweeper_money.log)。買了、需要AI、買失敗才多印一行重點。
"""
import os, subprocess, sys, time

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
LOG = os.path.join(HERE, "logs", "sweeper_money.log" if MONEY else "sweeper.log")
PY = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Python312", "python.exe")
KEEP = 500                      # 買完至少留的點數(跟巡場買空調一樣)


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = f"{time.strftime('%m-%d %H:%M:%S')} {msg}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def busy():
    try:
        return time.time() - os.path.getmtime(LOCK) < 30 * 60
    except OSError:
        return False


def main():
    import mumu_poop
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
    if busy():
        log("掃除機不在,但遊戲使用中,下輪再處理")
        return 0
    try:                         # 搶 lock;巡場/狩獵看到會讓出
        open(LOCK, "w", encoding="utf-8").write("掃除機檢查(自動)")
    except OSError:
        pass
    try:
        args = [PY, "equip.py"] + (["money"] if MONEY else []) + ["--item", "掃除機", "--keep", str(KEEP)]
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, cwd=HERE,
                           creationflags=0x08000000)        # CREATE_NO_WINDOW
        out = (r.stdout + r.stderr).strip()
        log("掃除機不在 → equip.py 結束代碼 %d:%s" % (r.returncode, " | ".join(out.splitlines()[-3:])))
        return r.returncode
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())

"""遊戲 lock(busy.lock = BLUE、busy_money.lock = 賺錢號)的共用寫法(2026-12-28)。

以前每支腳本各寫各的:週任務、圖鑑掃描出錯收尾時會把「別人的」lock 也刪掉(兩支程式就同時點同一台遊戲);
自動巡場遇到任何 lock 都整輪跳過(少巡 45 分鐘);跑超過 30 分鐘的巡場會被別支當成殘留檔。
規則:
- 檔案內容 = 誰在用。有「(自動)」= 自動程式,幾分鐘內會結束,可以等;沒有 = AI 巡場,不等也不搶。
- 超過 30 分鐘沒更新 = 殘留檔(程式當掉沒刪),可以蓋掉。
- 只刪自己的。
"""
import os, threading, time

STALE = 30 * 60


def owner(path):
    """誰在用;沒有 lock 或是殘留檔 → None。"""
    try:
        if time.time() - os.path.getmtime(path) >= STALE:
            return None
        with open(path, encoding="utf-8-sig") as f:
            return f.read().strip() or "?"
    except OSError:
        return None


def take(path, text, wait=0, step=5):
    """拿 lock:拿到 → None;沒拿到 → 占用者的名字。別的自動程式在用時最多等 wait 秒。"""
    end = time.time() + wait
    while True:
        who = owner(path)
        if who is None:
            try:
                if os.path.exists(path) and time.time() - os.path.getmtime(path) >= STALE:
                    os.remove(path)                     # 殘留檔(刪之前再看一次時間,可能剛被別支換成新的)
                with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY), "w", encoding="utf-8") as f:
                    f.write(text)
                return None
            except OSError:                             # 剛好被別支搶先建好
                who = owner(path) or "?"
        if time.time() >= end or ("(自動)" not in who and who != "?"):
            return who
        time.sleep(step)


def drop(path, text):
    """還 lock;內容不是自己的就不動。"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            if f.read().strip() != text:
                return False
        os.remove(path)
        return True
    except OSError:
        return False


def keep(path, text, every=300):
    """背景每 5 分鐘更新一次時間,跑超過 30 分鐘也不會被當成殘留檔。程式結束就停;要先停就對回傳的 Event 呼叫 set()。"""
    stop = threading.Event()

    def beat():
        while not stop.wait(every):
            if owner(path) == text:
                try:
                    os.utime(path)
                except OSError:
                    pass
    threading.Thread(target=beat, daemon=True).start()
    return stop

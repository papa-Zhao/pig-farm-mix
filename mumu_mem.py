"""透過 MuMu 的 adb root 唯讀遊戲記憶體(/proc/<pid>/mem)。只讀不寫。"""
import subprocess, re, time, sys, os, zlib
import numpy as np
from adb_path import ADB

# 預設 BLUE(16384);環境變數 MUMU_DEV=127.0.0.1:16416 → 賺錢號
DEV = os.environ.get("MUMU_DEV", "127.0.0.1:16384")
IS_BLUE = DEV == "127.0.0.1:16384"
PKG = "jp.j_o_e.NewPigCnt"
FAST = False                             # True = read_many 用壓縮讀法。routine.py 會打開;別支程式有些等待是靠掃描慢撐出來的,檢查過才開
PACK = 100                               # 一次指令最多讀幾塊:指令太長(約 4KB)adb 會整個沒有回應


def sh(cmd, binary=False, timeout=60):
    r = subprocess.run([ADB, "-s", DEV, "exec-out", cmd], capture_output=True, timeout=timeout)
    return r.stdout if binary else r.stdout.decode(errors="ignore")


def pid():
    """取得遊戲 pid。adb 斷線(device not found/offline)時自動 connect 重試,
    還是拿不到就丟出看得懂的錯誤,而不是 IndexError。"""
    for attempt in range(3):
        m = re.search(r"\b(\d+)\b", sh(f"pidof {PKG}"))
        if m:
            return int(m.group(1))
        subprocess.run([ADB, "connect", DEV], capture_output=True, timeout=20)
        time.sleep(2)
    raise RuntimeError(f"讀不到遊戲 pid({DEV}):adb 沒連上,或遊戲沒開(用 `HD-Adb.exe devices` 確認)")


def maps(p):
    out = []
    for line in sh(f"cat /proc/{p}/maps").splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+) (\S+) \S+ \S+ \S+\s*(.*)", line)
        if m:
            out.append((int(m.group(1), 16), int(m.group(2), 16), m.group(3), m.group(4)))
    return out


def read(p, addr, size):
    """dd 從 /proc/pid/mem 讀一段(4096 對齊)。"""
    bs = 4096
    skip = addr // bs
    cnt = (addr + size + bs - 1) // bs - skip
    data = sh(f"dd if=/proc/{p}/mem bs={bs} skip={skip} count={cnt} 2>/dev/null", binary=True)
    off = addr - skip * bs
    return data[off:off + size]


def read_many(p, regs):
    """讀很多塊(掃整個遊戲記憶體用),依 regs 的順序給出每一塊的內容。
    FAST:在模擬器裡一次讀完、壓縮後才傳(約 100MB 只傳 10MB),掃一次 3.7 秒 → 0.7~0.9 秒(2026-12-29 兩台實測,內容一樣)。
    長度不對(遊戲剛好放掉其中一塊)、adb 出錯 → 這支程式後面都改回一塊一塊讀。"""
    global FAST
    regs = list(regs)
    if FAST:
        try:
            return _packed(p, regs)
        except (OSError, ValueError, zlib.error, subprocess.SubprocessError):
            FAST = False
    return (read(p, s, e - s) for s, e in regs)


def _packed(p, regs):
    out = []
    for i in range(0, len(regs), PACK):
        part = regs[i:i + PACK]
        d = zlib.decompress(sh("for r in " + " ".join(f"{s}:{e - s}" for s, e in part) + f"; do dd if=/proc/{p}/mem bs=1048576 "
                               "iflag=skip_bytes,count_bytes skip=${r%:*} count=${r#*:} 2>/dev/null; done | gzip -1", binary=True), 31)
        if len(d) != sum(e - s for s, e in part):
            raise ValueError("讀到的長度不對")
        o = 0
        for s, e in part:
            out.append(d[o:o + e - s])
            o += e - s
    return out


if __name__ == "__main__":
    p = pid()
    ms = maps(p)
    rw = [m for m in ms if m[2].startswith("rw")]
    tot = sum(e - s for s, e, _, _ in rw)
    print("pid", p, "maps", len(ms), "rw regions", len(rw), "rw MB", tot >> 20)
    names = {}
    for s, e, perm, name in rw:
        k = name if name else "[anon]"
        k = re.sub(r"\[anon:([^\]]+?)(\d*)\]", r"[anon:\1]", k)
        names[k] = names.get(k, 0) + (e - s)
    for k, v in sorted(names.items(), key=lambda x: -x[1])[:25]:
        print(f"  {v >> 20:6} MB  {k}")
    big = max(rw, key=lambda m: m[1] - m[0])
    t = time.time(); d = read(p, big[0], 16 << 20); print("read 16MB", len(d), round(time.time() - t, 2), "s")

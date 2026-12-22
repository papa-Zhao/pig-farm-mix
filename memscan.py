"""從 Windows 端唯讀 BlueStacks(HD-Player.exe)的記憶體,找遊戲內部的計時數值。
只讀不寫,不改遊戲、不在模擬器裡裝任何東西。"""
import ctypes, ctypes.wintypes as wt, subprocess, sys, time
import numpy as np

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
PROCESS_QUERY_INFORMATION, PROCESS_VM_READ = 0x0400, 0x0010
MEM_COMMIT, PAGE_NOACCESS, PAGE_GUARD = 0x1000, 0x01, 0x100


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD), ("RegionSize", ctypes.c_size_t),
                ("State", wt.DWORD), ("Protect", wt.DWORD), ("Type", wt.DWORD)]


k32.OpenProcess.restype = wt.HANDLE
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


def find_pid(name="HD-Player.exe"):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True).stdout
    pids = [int(l.split('","')[1]) for l in out.splitlines() if l.startswith('"')]
    return pids


class Proc:
    def __init__(self, pid):
        self.h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not self.h:
            raise OSError(f"OpenProcess 失敗 {ctypes.get_last_error()}")

    def regions(self, min_size=0):
        addr, mbi, out = 0, MBI(), []
        while k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            if (mbi.State == MEM_COMMIT and not (mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD))
                    and mbi.RegionSize >= min_size):
                out.append((mbi.BaseAddress or 0, mbi.RegionSize, mbi.Protect, mbi.Type))
            addr = (mbi.BaseAddress or 0) + mbi.RegionSize
            if addr >= 0x7FFFFFFFFFFF:
                break
        return out

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(n)):
            return None
        return buf.raw[:n.value]


def enable_debug_privilege():
    """系統管理員身分執行時,開啟 SeDebugPrivilege 才讀得到別的程式的記憶體。"""
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    tok = wt.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x20 | 0x8, ctypes.byref(tok)):
        return False

    class LUID(ctypes.Structure):
        _fields_ = [("Low", wt.DWORD), ("High", wt.LONG)]

    class TP(ctypes.Structure):
        _fields_ = [("Count", wt.DWORD), ("Luid", LUID), ("Attr", wt.DWORD)]
    luid = LUID()
    if not adv.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
        return False
    tp = TP(1, luid, 2)
    adv.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None)
    return ctypes.get_last_error() == 0


if __name__ == "__main__":
    import os
    out = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "memscan_result.txt"), "w", encoding="utf-8")
    def say(*a):
        print(*a); print(*a, file=out); out.flush()
    say("時間", time.strftime("%H:%M:%S"), "debug 權限:", enable_debug_privilege())
    pids = find_pid()
    say("HD-Player pids", pids)
    for pid in pids:
        try:
            p = Proc(pid)
        except OSError as e:
            say(pid, e); continue
        rs = p.regions()
        say(pid, "regions", len(rs), "total GB", round(sum(r[1] for r in rs) / 2**30, 2))
        for b, s, pr, ty in sorted(rs, key=lambda r: -r[1])[:3]:
            ok = n = 0
            for off in range(0, s, 64 << 20):
                n += 1
                ok += p.read(b + off, 1 << 20) is not None
            say(f"  {b:#x} {s >> 20} MB  試讀 {n} 處,讀得到 {ok} 處  (錯誤碼 {ctypes.get_last_error()})")
    say("完成")
    if sys.stdin.isatty():
        input("按 Enter 關閉")

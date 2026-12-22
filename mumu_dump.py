"""傾印指定位址附近的記憶體(只讀)。用法: python mumu_dump.py 0xADDR [before] [size]"""
import sys, struct
from mumu_mem import pid, read

p = pid()
addr = int(sys.argv[1], 16)
before = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x60
size = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x100
base = addr - before
d = read(p, base, size)
for o in range(0, len(d), 8):
    q = struct.unpack_from("<Q", d, o)[0]
    f = struct.unpack_from("<2f", d, o)
    i = struct.unpack_from("<2i", d, o)
    print(f"{base + o:#x} {o - before:+5x}  {q:#018x}  f={f[0]:.5g},{f[1]:.5g}  i={i}")

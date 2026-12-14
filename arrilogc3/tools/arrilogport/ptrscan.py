# -*- coding: utf-8 -*-
"""164: find any pointer (u64/u32, with/without bit33) into the gamma-set table or record area."""
import struct, numpy as np

APP = r"work/compress_pr_app.bin"
data = open(APP, "rb").read()
BASE = 0x1CA36000        # low32 offset
FULL = 0x11CA36000       # full VA offset (bit33 set)

regions = {
    "gamma-set table": (0x1D0B8E8, 0x1D0C2F8),
    "record array":    (0x1D0D1A0, 0x1D13800),
    "style table":     (0x1D13800, 0x1D18A80),
    "short-name tbl":  (0x1D335A8, 0x1D336C8),
}

def scan(lo, hi, label):
    print("== %s  [0x%X,0x%X)" % (label, lo, hi))
    # u64 with bit33 (0x1_....) and without
    found = {}
    n = len(data)
    for off in range(0, n-8, 4):
        v = struct.unpack_from("<Q", data, off)[0]
        if (v >> 32) in (1,):
            f = v - 0x100000000
        else:
            f = v
        if lo <= f < hi:
            found.setdefault((f, off), True)
    for (f, off), _ in sorted(found.items()):
        print("   slot @0x%X -> file 0x%X" % (off, f))
    # u32
    for off in range(0, n-4, 4):
        v = struct.unpack_from("<I", data, off)[0]
        if lo <= v < hi:
            print("   u32 slot @0x%X -> 0x%X" % (off, v))

for k, (lo, hi) in regions.items():
    scan(lo, hi, k)

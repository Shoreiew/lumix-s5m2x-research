# -*- coding: utf-8 -*-
"""164: parse the gamma-set table (id + 4 (Y,X) record pointer pairs)."""
import struct, numpy as np

APP = r"work/compress_pr_app.bin"
data = open(APP, "rb").read()
REC0 = 0x1D0D1A0
STRIDE = 0x48
LIMIT = 0x1D0D1A0

def recidx(v):
    f = v - 0x100000000 if (v >> 32) == 1 else v
    if REC0 <= f < REC0 + 126*0xD0:
        return (f - REC0)//0xD0
    return None

# find table start: look for run of consecutive ids at stride 0x48
best = None
for start in range(0x1D0B400, 0x1D0B931, 4):
    n = 0
    while True:
        o = start + n*STRIDE
        if o+4 > LIMIT: break
        v = struct.unpack_from("<I", data, o)[0]
        # expect id sequence starting arbitrary, consecutive
        if n == 0:
            pass
        else:
            if v != first + n:
                break
        if n == 0: first = v
        n += 1
    if best is None or n > best[1]:
        best = (start, n, first)
print("best table start: 0x%X  count=%d  first_id=0x%X" % best)

start, count, first = best
rows = []
for k in range(count):
    o = start + k*STRIDE
    sid = struct.unpack_from("<I", data, o)[0]
    ptrs = struct.unpack_from("<8Q", data, o+8)
    idxs = [recidx(p) for p in ptrs]
    rows.append((sid, idxs, ptrs))

print("\nset  | slot1    slot2    slot3    slot4   (record idx; hdr8 s16 / hdr10 u16 / Ymax)")
for sid, idxs, ptrs in rows:
    parts = []
    for ix in idxs:
        if ix is None:
            parts.append("  --  ")
        else:
            o = REC0 + ix*0xD0
            s16 = struct.unpack_from("<h", data, o+8)[0]
            u16 = struct.unpack_from("<H", data, o+10)[0]
            ymax = struct.unpack_from("<H", data, o+0x6E+96)[0]
            parts.append("%3d(%6d,%4d,%5d)" % (ix, s16, u16, ymax))
    print("0x%02X | %s" % (sid, " ".join(parts)))

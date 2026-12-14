# -*- coding: utf-8 -*-
"""164: parse gamma-set table with correct VA->file mapping."""
import struct

APP = r"work/compress_pr_app.bin"
data = open(APP, "rb").read()
REC0 = 0x1D0D1A0
BASE = 0x1CA36000
START = 0x1D0B618
STRIDE = 0x48
END = 0x1D0D1A0

def foff(v):
    lo = v & 0xFFFFFFFF
    return lo - BASE

def recidx(v):
    f = foff(v)
    if REC0 <= f < REC0 + 126*0xD0 and (f - REC0) % 0xD0 == 0:
        return (f - REC0)//0xD0
    return None

rows = []
o = START
while o + STRIDE <= END:
    sid = struct.unpack_from("<I", data, o)[0]
    ptrs = struct.unpack_from("<8Q", data, o+8)
    idxs = [recidx(p) for p in ptrs]
    rows.append((o, sid, idxs))
    o += STRIDE

print("entries:", len(rows), " ids:", rows[0][1], "..", hex(rows[-1][1]))
print("\nset  off       slot1        slot2        slot3        slot4")
bad = 0
for o, sid, idxs in rows:
    if sid > 0x200: bad += 1
    parts = []
    for j in range(4):
        a, b = idxs[2*j], idxs[2*j+1]
        def fmt(ix):
            if ix is None: return "  -- "
            r = REC0 + ix*0xD0
            s16 = struct.unpack_from("<h", data, r+8)[0]
            u16 = struct.unpack_from("<H", data, r+10)[0]
            ymax = struct.unpack_from("<H", data, r+0x6E+96)[0]
            return "%3d[%6d,%4d,%4d]" % (ix, s16, u16, ymax)
        parts.append("%s/%s" % (fmt(a), fmt(b)))
    print("0x%02X 0x%06X %s" % (sid, o, " ".join(parts)))

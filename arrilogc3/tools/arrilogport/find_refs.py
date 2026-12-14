# -*- coding: utf-8 -*-
"""164: hunt for record references, style table structure, header semantics."""
import struct, hashlib, re, json, os

APP = r"work/compress_pr_app.bin"
app = open(APP, "rb").read()
BASE_FILE = 0x1CA36000          # VA low32 = file offset + this
REC_BASE_F = 0x1D0D1A0
REC_BASE_VA = REC_BASE_F + BASE_FILE
STYLE_F = 0x1D13800

def va(f):
    return f + BASE_FILE

def find_all(pat):
    out = []
    i = app.find(pat)
    while i >= 0:
        out.append(i)
        i = app.find(pat, i+1)
    return out

print("=== 1. pointers to record array base and V-Log record ===")
for f in (REC_BASE_F, 0x1D12A30, 0x1D12FE0, STYLE_F):
    v = va(f)
    print("  file 0x%X  VA 0x%X" % (f, v))
    for name, pat in (("u64", struct.pack("<Q", v)),
                      ("u32", struct.pack("<I", v)),
                      ("u64|0x1_00000000(hi1)", struct.pack("<Q", v | 0x100000000))):
        hits = find_all(pat)
        print("     %-22s hits=%d  %s" % (name, len(hits), [hex(h) for h in hits[:12]]))

print("\n=== 2. any 'ARRI' / 'LogC' strings ===")
for s in (b"ARRI", b"LogC", b"Log C", b"ALEXA", b"709"):
    hits = find_all(s)
    print("  %-8s hits=%d %s" % (s, len(hits), [hex(h) for h in hits[:10]]))

print("\n=== 3. 20 style records: first 0x20 bytes + tail ===")
for i in range(20):
    o = STYLE_F + i*0x424
    r = app[o:o+0x424]
    print("  id %2d @0x%X  head=%s  tail3F0=%s" % (
        i, o, " ".join("%02X" % b for b in r[:16]),
        " ".join("%02X" % b for b in r[0x3F0:0x3F0+16])))

print("\n=== 4. fields that differ between style records (search for gamma id) ===")
# compare each record against id 0 and list byte positions where 2..8 records share a value pattern
recs = [app[STYLE_F+i*0x424:STYLE_F+(i+1)*0x424] for i in range(20)]
diffpos = [p for p in range(0x424) if len(set(r[p] for r in recs)) > 1]
print("  differing byte positions:", len(diffpos))
# group positions into runs
runs = []
for p in diffpos:
    if runs and p == runs[-1][1]+1:
        runs[-1][1] = p
    else:
        runs.append([p, p])
for a, b in runs:
    if b - a >= 0:
        print("   +0x%03X..+0x%03X (%d B)  vals per id: %s" % (a, b, b-a+1,
              " ".join(str(int.from_bytes(recs[i][a:b+1], "little")) if b-a+1 <= 4 else recs[i][a:b+1].hex() for i in range(20))))

print("\n=== 5. short name table 0x1D335A8 and neighbors ===")
o = 0x1D335A8
for i in range(24):
    e = app[o+i*8:o+(i+1)*8]
    print("  idx %2d: %s  u16=%s" % (i, e.hex(), struct.unpack("<4H", e)))

print("\n=== 6. region 0x1D33400..0x1D33B00 strings/hex ===")
o = 0x1D33400
chunk = app[o:o+0x700]
for m in re.finditer(rb"[\x20-\x7e]{4,}", chunk):
    print("  0x%X: %r" % (o+m.start(), m.group()))

print("\n=== 7. scan for gamma-set table: u16 sequence containing 109 or 26 near record array ===")
# search u64 pointer table: any 8-byte value in record-array range
lo, hi = REC_BASE_VA, REC_BASE_VA + 126*0xD0
hits = []
for i in range(0, len(app)-8, 8):
    v = struct.unpack_from("<Q", app, i)[0]
    if lo <= v < hi:
        hits.append((i, v))
print("  aligned u64 in record-array range: %d" % len(hits))
for i, v in hits[:40]:
    print("    @0x%X -> 0x%X idx=%d" % (i, v, (v-lo)//0xD0))

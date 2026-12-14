# -*- coding: utf-8 -*-
"""164: dump pointer tables before the gamma record array; resolve names; find code xrefs."""
import struct, re, os

APP = r"work/compress_pr_app.bin"
app = open(APP, "rb").read()
BASE = 0x1CA36000

def va2f(v): return v - BASE
def f2va(f): return f + BASE

# region before the record array
start, end = 0x1D0B900, 0x1D0D1A0
print("=== region 0x%X..0x%X (%d B) as u32 pointers ===" % (start, end, end-start))
for o in range(start, end, 4):
    v = struct.unpack_from("<I", app, o)[0]
    tag = ""
    if 0x1E740000 <= v < 0x1E760000:  # data pointers in our area
        tag = "<- VA 0x%X (file 0x%X)" % (v, va2f(v))
    print("  0x%X: %08X %s" % (o, v, tag))

print("\n=== first 0x400 bytes hex of region ===")
for o in range(start, start+0x400, 16):
    print("  0x%X: %s" % (o, " ".join("%02X" % b for b in app[o:o+16])))

print("\n=== strings in region ===")
for m in re.finditer(rb"[\x20-\x7e]{3,}", app[start:end]):
    print("  0x%X: %r" % (start+m.start(), m.group()))

print("\n=== resolve all u32/u64 pointers in region ===")
def resolve(v):
    f = va2f(v)
    if 0 <= f < len(app):
        # is it a string?
        s = app[f:f+40].split(b"\0")[0]
        if 2 <= len(s) and all(32 <= c < 127 for c in s):
            return "str %r" % s
        return "data"
    return "?"

for o in range(start, end, 8):
    v64 = struct.unpack_from("<Q", app, o)[0]
    if 0x1E700000 <= v64 < 0x1E800000:
        print("  0x%X: u64 0x%X -> file 0x%X  %s" % (o, v64, va2f(v64), resolve(v64)))

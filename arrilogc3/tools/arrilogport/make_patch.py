# -*- coding: utf-8 -*-
"""164: build final patch artifacts + evidence dumps for the report."""
import struct, os, json, hashlib
import numpy as np

APP = r"work/compress_pr_app.bin"
ARR = r"work\arrilog\arrilog-extract"
OUT = r"work\arrilogport"
PATCH = os.path.join(OUT, "patch")
os.makedirs(PATCH, exist_ok=True)
app = open(APP, "rb").read()
R0, STRIDE, N = 0x1D0D1A0, 0xD0, 126
vlog = app[0x1D12A30:0x1D12A30+STRIDE]
off = open(os.path.join(ARR, "LogC3-EI800-DR-Boost-off.bin"), "rb").read()
on = open(os.path.join(ARR, "LogC3-EI800-DR-Boost-on.bin"), "rb").read()

print("record array: 0x%X .. 0x%X  (%d x 0x%X = 0x%X)" % (R0, R0+N*STRIDE, N, STRIDE, N*STRIDE))
print("VLog copies 109..117: 0x%X .. 0x%X" % (R0+109*STRIDE, R0+117*STRIDE+STRIDE))

# --- nine-record block, keep each 12-byte header, swap X+Y ---
b0 = R0 + 109*STRIDE
before = app[b0:b0+9*STRIDE]
blk = bytearray(before)
for k in range(9):
    o = k*STRIDE
    blk[o+0x0C:o+STRIDE] = off[0x0C:STRIDE]
after = bytes(blk)
open(os.path.join(PATCH, "block_before_0x1D12A30.bin"), "wb").write(before)
open(os.path.join(PATCH, "block_after_0x1D12A30.bin"), "wb").write(after)
print("block sha before", hashlib.sha256(before).hexdigest())
print("block sha after ", hashlib.sha256(after).hexdigest())
diffs = [i for i in range(len(before)) if before[i] != after[i]]
print("bytes changed in block: %d, span 0x%X..0x%X" % (len(diffs), diffs[0], diffs[-1]))

# --- single record 109 ---
single = bytearray(vlog); single[0x0C:0xD0] = off[0x0C:0xD0]
open(os.path.join(PATCH, "record109_after.k0.bin"), "wb").write(bytes(single))
open(os.path.join(PATCH, "record109_before.k0.bin"), "wb").write(vlog)
print("record109 sha before", hashlib.sha256(vlog).hexdigest())
print("record109 sha after ", hashlib.sha256(bytes(single)).hexdigest())

# --- hardware register images (GMAL X/Y) ---
Xo = struct.unpack_from("<49H", off, 12); Yo = struct.unpack_from("<49H", off, 110)
gx = b"".join(struct.pack("<H", v) for v in Xo)
gy = b"".join(struct.pack("<H", v) for v in Yo)
open(os.path.join(PATCH, "gmal_x_0x16302400.bin"), "wb").write(gx)
open(os.path.join(PATCH, "gmal_y_0x16302480.bin"), "wb").write(gy)
print("GMAL X image 98 B sha", hashlib.sha256(gx).hexdigest()[:16])
print("GMAL Y image 98 B sha", hashlib.sha256(gy).hexdigest()[:16])
print("GMAL X first 8:", gx[:8].hex(), " GMAL Y first 8:", gy[:8].hex())

# --- evidence text ---
lines = []
lines.append("# 164 evidence - byte level")
lines.append("")
lines.append("## 12-byte headers")
for nm, r in (("VLog k0 (set26)", vlog), ("ARRI DR-off", off), ("ARRI DR-on", on)):
    lines.append("%-16s %s" % (nm, " ".join("%02X" % b for b in r[:12])))
lines.append("")
lines.append("## changed byte offsets (record 109 vs ARRI-off)")
d = [i for i in range(0xD0) if vlog[i] != off[i]]
for i in range(0, 0xD0, 16):
    line = []
    for j in range(16):
        if i+j in d:
            line.append("%02X->%02X" % (vlog[i+j], off[i+j]))
        else:
            line.append("  ..   ")
    lines.append("+%03X  %s" % (i, " ".join(line)))
open(os.path.join(OUT, "byte_diff_evidence.txt"), "w", encoding="utf-8").write("\n".join(lines))

# --- json summary ---
summary = dict(
    app_sha256=hashlib.sha256(app).hexdigest(),
    record_array=dict(file=hex(R0), count=N, stride=hex(STRIDE)),
    vlog_copies=dict(first=hex(R0+109*STRIDE), last=hex(R0+117*STRIDE+STRIDE), count=9),
    record109=dict(file=hex(R0+109*STRIDE), va=hex(R0+109*STRIDE+0x1CA36000),
                   pa=hex(R0+109*STRIDE+0x4CA36000),
                   head="31 0E 0A 00 00 00 00 00 2B FF 00 00",
                   x_off="+0x0C", y_off="+0x6E", sha=hashlib.sha256(vlog).hexdigest()),
    arri=dict(off_sha=hashlib.sha256(off).hexdigest(), on_sha=hashlib.sha256(on).hexdigest(),
              off_head="31 0E 0A 00 00 00 00 00 55 FD 00 00",
              on_head="31 0E 0A 00 00 00 00 00 AB FC 00 00",
              x_max=16383, y_max_off=782, y_max_on=833),
    gamma_sets=dict(table=hex(0x1D0B618), stride=hex(0x48), count=95,
                    set26=hex(0x1D0B618+26*0x48), set26_ptr_record=109,
                    set65=hex(0x1D0B618+65*0x48), set65_ptr_record=117),
    registers=dict(GMCTL="0x16302220", GMAL_X="0x16302400", GMAL_Y="0x16302480"),
)
open(os.path.join(OUT, "summary.json"), "w").write(json.dumps(summary, indent=1))
print("\nsaved byte_diff_evidence.txt / summary.json")

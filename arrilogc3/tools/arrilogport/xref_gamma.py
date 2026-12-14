# -*- coding: utf-8 -*-
"""164: xrefs into gamma record array / gamma-set table; disassemble readers."""
import struct, sys
import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

APP = r"work/compress_pr_app.bin"
data = open(APP, "rb").read()
Z = np.load(r"work/colorhidden/index.npz")
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
md.detail = False

def dis(pc, n=40, before=0):
    start = pc - before*4
    out = []
    for ins in md.disasm(data[start:start+(before+n)*4], start):
        mark = ">>" if ins.address == pc else "  "
        out.append("%s %06X  %-8s %s" % (mark, ins.address, ins.mnemonic, ins.op_str))
    return "\n".join(out)

def hits_in(lo, hi):
    x_pc, x_tgt, x_kind = Z['x_pc'], Z['x_tgt'], Z['x_kind']
    m = (x_tgt >= lo) & (x_tgt < hi)
    return sorted(zip(x_pc[m].tolist(), x_tgt[m].tolist(), x_kind[m].tolist()))

print("=== xrefs into gamma-set table 0x1D0B920..0x1D0C2F8 ===")
for pc, tgt, kind in hits_in(0x1D0B920, 0x1D0C2F8):
    print("  pc=0x%X -> 0x%X kind=%d" % (pc, tgt, kind))

print("\n=== xrefs into record array 0x1D0D1A0..0x1D13800 ===")
for pc, tgt, kind in hits_in(0x1D0D1A0, 0x1D13800):
    print("  pc=0x%X -> 0x%X kind=%d" % (pc, tgt, kind))

print("\n=== xrefs into style table 0x1D13800..0x1D18A80 ===")
for pc, tgt, kind in hits_in(0x1D13800, 0x1D18A80):
    print("  pc=0x%X -> 0x%X kind=%d" % (pc, tgt, kind))

print("\n=== xrefs into 3D LUT ptr table 0x827BD0..0x827CF0 ===")
for pc, tgt, kind in hits_in(0x827BD0, 0x827CF0):
    print("  pc=0x%X -> 0x%X kind=%d" % (pc, tgt, kind))

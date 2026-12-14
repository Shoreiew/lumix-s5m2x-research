# -*- coding: utf-8 -*-
"""164: find ADRP sites targeting data pages of gamma tables and show following insns."""
import struct
import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

APP = r"work/compress_pr_app.bin"
data = open(APP, "rb").read()
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)

d = np.frombuffer(data[:len(data)//4*4], dtype=np.uint32)
is_adrp = ((d & 0x9F000000) == 0x90000000)
aidx = np.nonzero(is_adrp)[0]
immlo = ((d[aidx] >> 29) & 3).astype(np.int64)
immhi = ((d[aidx] >> 5) & 0x7FFFF).astype(np.int64)
imm = (immhi << 2) | immlo
imm = np.where(imm >= (1 << 20), imm - (1 << 21), imm)
pc = aidx.astype(np.int64) * 4
page = (pc & ~0xFFF) + (imm << 12)
reg = (d[aidx] & 0x1F).astype(np.int64)

TARGET_PAGES = {0x1D0B000, 0x1D0C000, 0x1D0D000, 0x1D13000, 0x1D12000}
sel = np.isin(page, list(TARGET_PAGES))
print("adrp sites into target pages:", sel.sum())
for k in np.nonzero(sel)[0]:
    p = int(pc[k]); r = int(reg[k]); pg = int(page[k])
    print("\n--- adrp @0x%X  x%d, page 0x%X" % (p, r, pg))
    for ins in md.disasm(data[p:p+20], p):
        print("   %06X  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str))
        if ins.address > p + 12:
            break

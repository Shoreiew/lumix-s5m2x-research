"""629: negatives for (1) ctx+0x10A/0x16C filler and (3) TDL setter dispatch."""
import re
import struct
import sys

import capstone as c
import numpy as np

from chain612 import Chain
from selector import BASE

TDL = 0x11BC560


def main():
    p = Chain()
    b = p.app
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True

    arr = np.frombuffer(b[:len(b)//4*4], '<u4')
    ix = np.flatnonzero((arr >> 26 & 31) == 5)
    dst = 4*(ix+((arr[ix].astype(np.int32) << 6) >> 6))
    bl = [int(i)*4 for i in ix[dst == TDL]]
    ptr = b.count(struct.pack('<Q', BASE+TDL))
    w = np.frombuffer(b[:len(b)//4*4], '<u4').astype(np.uint64)
    n = len(w)
    pc = BASE+(np.arange(n, dtype=np.uint64)*4)
    m = (w & np.uint64(0x9F00001F)) == np.uint64(0x90000000)
    j = np.flatnonzero(m)
    ww = w[j]
    immhi = (ww >> np.uint64(5)) & np.uint64(0x7FFFF)
    immlo = (ww >> np.uint64(29)) & np.uint64(3)
    imm = (immhi << np.uint64(2)) | immlo
    imm = np.where(imm >= np.uint64(1 << 20), imm-np.uint64(1 << 21), imm)
    page = (pc[j] & ~np.uint64(0xFFF))+(imm << np.uint64(12))
    add = 0
    for k, off in enumerate(j):
        nxt = int(w[off+1]) if off+1 < n else 0
        if (nxt & 0xFF800000) == 0x91000000 and int(page[k])+((nxt >> 10) & 0xFFF) == BASE+TDL:
            add += 1
    print('TDL setter: bl=%d ptr=%d adrp+add=%d' % (len(bl), ptr, add), file=sys.stderr)
    assert not bl and not ptr and add == 0

    sites = []
    for a, s, k, t in md.disasm_lite(b[:len(b)//4*4], 0):
        if k in ('str', 'strh') and re.search(r'\[x\d+, #(0x10a|0x16c)\]', t):
            if 0x800000 <= a < 0x8C0000:
                sites.append(a)
    print('PQ-area stores to 0x10A/0x16C: %d' % len(sites), file=sys.stderr)
    assert len(sites) == 10, len(sites)
    print('PASS: both open items have reproducible negative evidence', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

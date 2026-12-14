"""Assert: no code xref to the record/LUT descriptor area in the S1M2E app."""
import sys

import numpy as np

from chain612 import Chain
from selector import BASE

RANGES = [(0x1E86000, 0x1E86500), (0x1E870C0, 0x1E87120)]


def main():
    p = Chain()
    b = p.app
    w = np.frombuffer(b[:len(b)//4*4], '<u4').astype(np.uint64)
    n = len(w)
    pc = BASE+(np.arange(n, dtype=np.uint64)*4)
    m = (w & np.uint64(0x9F00001F)) == np.uint64(0x90000000)
    i = np.flatnonzero(m)
    ww = w[i]
    immhi = (ww >> np.uint64(5)) & np.uint64(0x7FFFF)
    immlo = (ww >> np.uint64(29)) & np.uint64(3)
    imm = (immhi << np.uint64(2)) | immlo
    imm = np.where(imm >= np.uint64(1 << 20), imm-np.uint64(1 << 21), imm)
    page = (pc[i] & ~np.uint64(0xFFF))+(imm << np.uint64(12))
    total = 0
    for lo, hi in RANGES:
        LO, HI = BASE+lo, BASE+hi
        hits = []
        for k, off in enumerate(i):
            nxt = int(w[off+1]) if off+1 < n else 0
            if (nxt & 0xFF800000) == 0x91000000:
                tgt = int(page[k])+((nxt >> 10) & 0xFFF)*(1 << (12 if (nxt >> 22) & 1 else 0))
                if LO <= tgt < HI:
                    hits.append((int(off)*4, tgt))
            if (nxt & 0xFFC00000) == 0xF9400000:
                tgt = int(page[k])+((nxt >> 10) & 0xFFF)*8
                if LO <= tgt < HI:
                    hits.append((int(off)*4, tgt))
        print('%#x-%#x code xrefs: %d' % (lo, hi, len(hits)), file=sys.stderr)
        total += len(hits)
    assert total == 0, 'record area became statically reachable; re-check 620'
    print('PASS: record/LUT descriptor area has no code xref via adrp+add/ldr', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

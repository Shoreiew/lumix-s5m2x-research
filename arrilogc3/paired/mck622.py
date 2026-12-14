"""622: MCK full chain coverage + LUT RAM literals in the S1M2E app."""
import csv
import re
import struct
import sys

import capstone as c

from chain612 import Chain

LO, HI = 0x11BCF00, 0x11C2000
LUTRAM = 0x16B00000


def main():
    p = Chain()
    b = p.app
    names = {int(r['addr'], 16): r['name'].split('F_R2Y.')[-1]
             for r in csv.DictReader(open('arrilogc3/paired/r2y_regs_s1m2e.csv'))}
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    offs = set()
    for a, s, k, t in md.disasm_lite(b[LO:HI], LO):
        if k not in ('str', 'strh'):
            continue
        m = re.match(r'w?\d+, \[x\d+, #(0x[0-9a-f]+)\]', t)
        if m:
            o = int(m.group(1), 16)
            if 0x1080 <= o <= 0x1C60:
                offs.add(o)
    mck = [o for o in offs if 'MCK' in names.get(0x16300000+o, '')]
    has_mck1 = any('MCK1' in names[0x16300000+o] for o in mck)
    print('MCK-range offsets %d, named MCK %d, MCK1 present %s' %
          (len(offs), len(mck), has_mck1), file=sys.stderr)
    assert len(mck) >= 500, len(mck)
    assert has_mck1

    lit = b.count(struct.pack('<Q', LUTRAM))
    print('LUT RAM %#x u64 literals: %d' % (LUTRAM, lit), file=sys.stderr)
    assert lit >= 10, lit
    print('PASS: S1M2E has the full MCK chain (>=500) and LUT RAM literals', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

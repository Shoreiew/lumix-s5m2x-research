"""623: align 443's S5M2X facts against S1M2E (LUT RAM loader + MCK chain)."""
import csv
import re
import sys

import capstone as c

from chain612 import Chain

LOADER = 0x11C83C8
LUTRAM_LIT = 0x11C84B8
MCK_CHAIN = (0x11BC400, 0x11C2000)


def main():
    p = Chain()
    b = p.app
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    names = {int(r['addr'], 16): r['name'].split('F_R2Y.')[-1]
             for r in csv.DictReader(open('arrilogc3/paired/r2y_regs_s1m2e.csv'))}

    # 1) LUT RAM loader: pipe<<19, +0x6A000, plane 0/1/2 -> +0/+0x400/+0x800, 0x200 copy
    txt = ['%s %s' % (k, t) for a, s, k, t in md.disasm_lite(b[LOADER:LOADER+0xC0], LOADER)]
    blob = ' | '.join(txt)
    assert 'ubfiz x0, x20, #0x13, #8' in blob
    assert '#0x6a, lsl #12' in blob
    assert '#0x400' in blob and '#0x800' in blob
    assert '#0x200' in blob
    import struct
    assert struct.unpack_from('<Q', b, LUTRAM_LIT)[0] == 0x16B00000
    print('LUT RAM loader OK: pipe<<19 + 0x6A000 + plane*0x400, 0x200 B copy', file=sys.stderr)

    # 2) MCK chain: halfword input offsets run 0x46 .. 0x88E
    offs = set()
    for a, s, k, t in md.disasm_lite(b[MCK_CHAIN[0]:MCK_CHAIN[1]], MCK_CHAIN[0]):
        m = re.match(r'w\d+, \[x1, #(0x[0-9a-f]+)\]', t)
        if m and k == 'ldrh':
            offs.add(int(m.group(1), 16))
    xs = sorted(offs)
    runs = []
    cur = [xs[0]]
    for o in xs[1:]:
        if o-cur[-1] == 2:
            cur.append(o)
        else:
            runs.append(cur)
            cur = [o]
    runs.append(cur)
    starts = [r[0] for r in runs if r[0] >= 0x46]
    assert 0x46 in starts, starts[:4]
    print('MCK input runs: %s (start 0x46, end %#x)' %
          ([(hex(r[0]), hex(r[-1]), len(r)) for r in runs], xs[-1]), file=sys.stderr)

    # 3) MCK register coverage
    roffs = set()
    for a, s, k, t in md.disasm_lite(b[MCK_CHAIN[0]:MCK_CHAIN[1]], MCK_CHAIN[0]):
        m = re.match(r'w?\d+, \[x\d+, #(0x[0-9a-f]+)\]', t)
        if m and k in ('str', 'strh'):
            o = int(m.group(1), 16)
            if 0x1080 <= o <= 0x1C60:
                roffs.add(o)
    mck = [o for o in roffs if 'MCK' in names.get(0x16300000+o, '')]
    assert len(mck) >= 500, len(mck)
    assert any('MCK1' in names[0x16300000+o] for o in mck)
    print('MCK regs covered: %d (MCK1 included)' % len(mck), file=sys.stderr)
    print('PASS: S1M2E LUT RAM loader and MCK chain match 443 structure', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

"""630: GMYB (0x16302C00-0x16302D60) has no R2Y-base writer in S1M2E."""
import re
import struct
import sys

import capstone as c

from chain612 import Chain

LO, HI = 0x16302C00, 0x16302D60
R2Y = 0x16300000


def main():
    p = Chain()
    b = p.app
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    pages, base, extra = {}, {}, {}
    by_base = {}
    for a, s, k, t in md.disasm_lite(b[:len(b)//4*4], 0):
        if k == 'adrp':
            m = re.match(r'(x\d+), #(0x[0-9a-f]+)', t)
            if m:
                pages[m.group(1)] = int(m.group(2), 16)
        elif k == 'ldr':
            m = re.match(r'(x\d+), \[(x\d+), #(0x[0-9a-f]+)\]', t)
            if m and m.group(2) in pages:
                fo = pages[m.group(2)]+int(m.group(3), 16)
                if 0 <= fo < len(b)-8:
                    base[m.group(1)] = struct.unpack_from('<Q', b, fo)[0]
                    extra[m.group(1)] = 0
        elif k == 'add':
            m = re.match(r'(x\d+), (x\d+), #(0x[0-9a-f]+)', t)
            if m and m.group(1) == m.group(2) and m.group(1) in base:
                extra[m.group(1)] += int(m.group(3), 16)
        elif k in ('str', 'strh'):
            m = re.match(r'w?\d+, \[(x\d+), #(0x[0-9a-f]+)\]', t)
            if not m:
                continue
            r = m.group(1)
            bv = base.get(r)
            if not bv:
                continue
            off = int(m.group(2), 16)
            if bv == R2Y:
                hit = LO <= R2Y+extra.get(r, 0)+off <= HI
            else:
                hit = 0x2C00 <= off <= 0x2D60
            if hit:
                by_base[bv] = by_base.get(bv, 0)+1
    print('GMYB-range writers by base: %s' %
          [(hex(k), v) for k, v in sorted(by_base.items())], file=sys.stderr)
    assert not by_base.get(R2Y), by_base
    assert by_base.get(0x16400000, 0) >= 20, by_base
    print('PASS: GMYB range has 0 R2Y-base writes; look-alikes are 0x16400000',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

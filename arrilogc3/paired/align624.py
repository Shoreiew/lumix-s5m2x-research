"""624: S1M2E gamma setter structure + GMR/GMG/GMB/GMYB write check."""
import re
import struct
import sys

import capstone as c

from chain612 import Chain

SETTER = 0x8ABE10
SEEDS = (0x5B2D305B, 0x9A1B2ABA, 0x219C529B, 0x911E8A2B)


def main():
    p = Chain()
    b = p.app
    blob = b[SETTER:SETTER+0x1F0]
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    txt = ['%s %s' % (k, t) for a, s, k, t in md.disasm_lite(blob, SETTER)]
    joined = ' | '.join(txt)
    # 种子由 mov/movk 两半拼成，按立即数核对
    for hi, lo in ((0x5B2D, 0x305B), (0x9A1B, 0x2ABA), (0x219C, 0x529B), (0x911E, 0x8A2B)):
        assert '#%#x' % lo in joined and '#%#x' % hi in joined, (hex(hi), hex(lo))
    assert joined.count('#0x62') >= 3, joined.count('#0x62')
    assert '#0x3ff' in joined and '#0xd' in joined
    assert '#0x66' in joined
    print('gamma setter @%#x: 4 seeds, 3x memcpy(0x62), clamp 0x3FF->+0x66, field 0xD' %
          SETTER, file=sys.stderr)

    # GMR/GMG/GMB/GMYB: no R2Y-based writes
    pages, base, extra = {}, {}, {}
    hits = []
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
            if base.get(m.group(1)) != 0x16300000:
                continue
            ad = 0x16300000+extra.get(m.group(1), 0)+int(m.group(2), 16)
            if 0x16302600 <= ad <= 0x16302D60:
                hits.append(ad)
    print('GMR/GMG/GMB/GMYB R2Y writes: %d' % len(hits), file=sys.stderr)
    assert not hits
    print('PASS: gamma setter matches 443; GMR/GMG/GMB/GMYB have no app writers',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

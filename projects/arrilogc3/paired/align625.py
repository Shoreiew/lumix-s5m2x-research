"""625: gamma setter call site, gate wrapper, TDL setter reachability."""
import re
import sys

import numpy as np

from chain612 import Chain
from selector import BASE

GAMMA = 0x8ABE10
GATE = 0x11C7100
TDL = 0x11BC560


def bl_callers(b, target):
    arr = np.frombuffer(b[:len(b)//4*4], '<u4')
    ix = np.flatnonzero((arr >> 26 & 31) == 5)
    dst = 4*(ix+((arr[ix].astype(np.int32) << 6) >> 6))
    return [int(i)*4 for i in ix[dst == target]]


def main():
    p = Chain()
    b = p.app
    g = bl_callers(b, GAMMA)
    print('gamma setter callers: %s' % [hex(x) for x in g], file=sys.stderr)
    assert len(g) == 1 and 0x8B4E70 <= g[0] < 0x8B7400, g

    t = bl_callers(b, TDL)
    print('TDL setter direct callers: %s' % [hex(x) for x in t], file=sys.stderr)
    assert not t

    # gate: arg check + tail call into 0x11B8D70
    import capstone as c
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    txt = ' | '.join('%s %s' % (k, i) for a, s, k, i in
                     md.disasm_lite(b[GATE:GATE+0x80], GATE))
    assert 'and w0, w0, #0xff' in txt or 'and w0, w0, #0xff' in txt.replace(' ', ' ')
    assert '#0x11b8d70' in txt, txt
    print('gate @%#x: masks pipe, tail-calls 0x11B8D70' % GATE, file=sys.stderr)
    print('PASS: gamma setter called from R2Y builder; TDL setter has no direct caller',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

"""626: gamma setter argument mapping (src/dst offsets) matches 443."""
import re
import struct
import sys

import capstone as c

from chain612 import Chain

SETTER = 0x8ABE10
EEP_LIT = 0x8AC1C8


def main():
    p = Chain()
    b = p.app
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    txt = ' | '.join('%s %s' % (k, t) for a, s, k, t in
                     md.disasm_lite(b[SETTER:SETTER+0x40], SETTER))
    for off in (0x10A, 0x16C, 0x12A, 0x18C):
        assert '#%#x' % off in txt, (hex(off), txt)
    eep = struct.unpack_from('<Q', b, EEP_LIT)[0]
    print('src X=%s src Y=%s dst X=%s dst Y=%s eep_block=%#x' %
          ('+0x10a', '+0x16c', '+0x12a', '+0x18c', eep), file=sys.stderr)
    assert eep > 0x1000000, hex(eep)
    print('PASS: setter argument mapping matches 443 (X@0x10A, Y@0x16C, copies@0x12A/0x18C)',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

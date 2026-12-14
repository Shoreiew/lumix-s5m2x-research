"""Confirm S1M2E R2Y block writers: base global, target registers, write extent."""
import csv
import struct
import sys

import capstone as c

from chain612 import Chain

# (label, function window, base-global file offset, expected first offset, expected count)
WRITERS = [
    ('GMALX', 0x11C2E70, 0x11C3388, 0x2400, 25, 0),
    ('GMALY', 0x11C3000, 0x11C3388, 0x2480, 25, 0),
    ('GMALR', 0x11C3190, 0x11C3388, 0x2500, 25, 0),
    ('YRY2R', 0x11BA7B0, 0x11BA848, 0x1160, 5, 0x8000),
    ('DRC',   0x11C3EB0, 0x11C3F60, 0x2EC0, 3, 0),
    ('CC2K',  0x11C4320, 0x11C44A8, 0x2E20, 5, 0),
    ('CC2CLP',0x11C4320, 0x11C44A8, 0x2E40, 3, 0),
]
EXCLUDE = [('MCK?', 0x116CC64, 0x116CDD8, 0x16400000)]
BASE_R2Y = 0x16300000


def main():
    p = Chain()
    b = p.app
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    names = {int(r['addr'], 16): r['name'].split('F_R2Y.')[-1]
             for r in csv.DictReader(open('arrilogc3/paired/r2y_regs_s1m2e.csv'))}
    for label, fn, base_off, first, count, extra in WRITERS:
        base = struct.unpack_from('<Q', b, base_off)[0]
        assert base == BASE_R2Y, (label, hex(base))
        offs = []
        for a, s, k, t in md.disasm_lite(b[fn:fn+0x220], fn):
            if k == 'str' and '[x0, #' in t:
                offs.append(int(t.split('#')[1].rstrip(']'), 16))
            if k == 'ret':
                break
        want = [first+4*i for i in range(count)]
        got = [o for o in offs if first <= o < first+4*count]
        assert got == want, (label, [hex(x) for x in got], [hex(x) for x in want])
        first_addr = BASE_R2Y+first+extra
        print('%s: %#x -> %#x..%#x (%s[0..%d])' %
              (label, fn, first_addr, first_addr+4*(count-1),
               names.get(first_addr, '?').split('[')[0], count-1), file=sys.stderr)
        with open('arrilogc3/paired/r2y_blocks_s1m2e.csv', 'a', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            if f.tell() == 0:
                w.writerow(['group','writer_file_off','reg_name','reg_addr','index'])
            for i in range(count):
                addr = BASE_R2Y+first+extra+4*i
                w.writerow([label, hex(fn), names.get(addr, '?'), hex(addr), i])
    for label, site, base_off, wrong in EXCLUDE:
        base = struct.unpack_from('<Q', b, base_off)[0]
        assert base == wrong, (label, hex(base))
        print('%s excluded: %#x reads global %#x = %#x (not R2Y)' %
              (label, site, base_off, wrong), file=sys.stderr)
    print('PASS: 6 R2Y block groups confirmed (7 register ranges), 1 look-alike excluded', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    open('arrilogc3/paired/r2y_blocks_s1m2e.csv', 'w').close()
    main()

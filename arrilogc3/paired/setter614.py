"""Enumerate the S1M2E R2Y bit-field setters and map them to register names."""
import csv
import re
import sys

import capstone as c

from chain612 import Chain

LO, HI = 0x11A0000, 0x11D0000
PAGE = 0x11B8000
BASE_R2Y = 0x16300000


def enumerate_setters(app):
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    ins = {a: (k, t) for a, s, k, t in md.disasm_lite(app[LO:HI], LO)}
    out = []
    for a in sorted(ins):
        k, t = ins[a]
        if k != 'ubfiz' or '#0x13, #8' not in t:
            continue
        seq = ' | '.join('%s %s' % ins[a+4*i] for i in range(8) if a+4*i in ins)
        m1 = re.search(r'ldr w2, \[x0, #(0x[0-9a-f]+)\]', seq)
        m2 = re.search(r'bfi w2, w1, #(0x[0-9a-f]+|\d+), #(\d+)', seq)
        if not (m1 and m2):
            continue
        extra = 0x8000 if '#8, lsl #12' in seq else 0
        bit = int(m2.group(1), 16) if m2.group(1).startswith('0x') else int(m2.group(1))
        out.append((a, BASE_R2Y+int(m1.group(1), 16)+extra, bit, int(m2.group(2)), extra))
    return out


def load_names(path):
    names = {int(r['addr'], 16): r['name'].split('F_R2Y.')[-1]
             for r in csv.DictReader(open(path))}
    return names


def main():
    p = Chain()
    names = load_names('arrilogc3/paired/r2y_regs_s1m2e.csv')
    rows = enumerate_setters(p.app)
    assert len(rows) == 14, len(rows)
    missing = [hex(addr) for _, addr, _, _, _ in rows if addr not in names]
    assert not missing, missing
    with open('arrilogc3/paired/r2y_setters_s1m2e.csv', 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['setter_file_off', 'reg_addr', 'reg_name', 'bit', 'field_width', 'extra_add'])
        for a, addr, bit, width, extra in rows:
            w.writerow([hex(a), hex(addr), names[addr], bit, width, hex(extra)])
    for a, addr, bit, width, extra in rows:
        print('%#x %#x %-14s bit %-2d w%d %s' %
              (a, addr, names[addr], bit, width, '+0x8000' if extra else ''), file=sys.stderr)
    print('PASS: 14 R2Y bit setters, all mapped to named registers', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

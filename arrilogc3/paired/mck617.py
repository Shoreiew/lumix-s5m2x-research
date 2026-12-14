"""Resolve real R2Y register writes in S1M2E app: base global + +0x8000 + offset."""
import csv
import re
import struct
import sys

import capstone as c

from chain612 import Chain

R2Y = 0x16300000


def resolve_writes(app):
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    pages, base, extra, hits = {}, {}, {}, []
    for a, s, k, t in md.disasm_lite(app[:len(app)//4*4], 0):
        if k == 'adrp':
            m = re.match(r'(x\d+), #(0x[0-9a-f]+)', t)
            if m:
                pages[m.group(1)] = int(m.group(2), 16)
        elif k == 'ldr':
            m = re.match(r'(x\d+), \[(x\d+), #(0x[0-9a-f]+)\]', t)
            if m and m.group(2) in pages:
                fo = pages[m.group(2)]+int(m.group(3), 16)
                if 0 <= fo < len(app)-8:
                    base[m.group(1)] = struct.unpack_from('<Q', app, fo)[0]
                    extra[m.group(1)] = 0
        elif k == 'add':
            m = re.match(r'(x\d+), (x\d+), #(0x[0-9a-f]+)', t)
            if m and m.group(1) == m.group(2) and m.group(1) in base:
                extra[m.group(1)] += int(m.group(3), 16)
            else:
                m = re.match(r'(x\d+), (x\d+), #8, lsl #12', t)
                if m and m.group(1) == m.group(2) and m.group(1) in base:
                    extra[m.group(1)] += 0x8000
        elif k in ('str', 'strh', 'stp'):
            m = re.match(r'w?\d+, \[(x\d+), #(0x[0-9a-f]+)\]', t)
            if not m:
                continue
            r = m.group(1)
            if base.get(r) != R2Y:
                continue
            hits.append((a, R2Y+extra.get(r, 0)+int(m.group(2), 16)))
    return hits


def main():
    p = Chain()
    names = {int(r['addr'], 16): r['name'].split('F_R2Y.')[-1]
             for r in csv.DictReader(open('arrilogc3/paired/r2y_regs_s1m2e.csv'))}
    hits = resolve_writes(p.app)
    named = [(a, ad, names[ad]) for a, ad in hits if ad in names]
    cc0 = [(a, ad, n) for a, ad, n in named if 'CC0K' in n]
    mck = [(a, ad, n) for a, ad, n in named if 'MCK' in n]
    print('resolved R2Y writes: %d, named: %d, distinct: %d' %
          (len(hits), len(named), len({ad for _, ad in hits})), file=sys.stderr)
    print('CC0K writes: %d %s' % (len(cc0), [(hex(a), hex(ad), n) for a, ad, n in cc0]),
          file=sys.stderr)
    print('MCK writes: %d, distinct %d, sample %s' %
          (len(mck), len({ad for _, ad, _ in mck}),
           [(hex(a), hex(ad), n) for a, ad, n in mck[:6]]), file=sys.stderr)
    assert len(cc0) == 7, len(cc0)
    assert {n for _, _, n in cc0} == {'CC0KB[0]', 'CC0KB[1]', 'CC0K[0]', 'CC0K[1]',
                                      'CC0K[2]', 'CC0K[3]', 'CC0K[4]'}
    assert len({ad for _, ad, _ in mck}) >= 49, len({ad for _, ad, _ in mck})
    assert all(a >= 0x11BC000 for a, _, _ in cc0)
    with open('arrilogc3/paired/r2y_app_writes_s1m2e.csv', 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['store_file_off', 'reg_addr', 'reg_name'])
        for a, ad, n in sorted(named, key=lambda x: x[1]):
            w.writerow([hex(a), hex(ad), n])
    print('PASS: CC0K 7 writes + %d MCK writes resolved in app' %
          len({ad for _, ad, _ in mck}), file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

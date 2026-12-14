# -*- coding: utf-8 -*-
import sys, struct
sys.path.insert(0, r'work\modedeep')
import mm

def parse(main_off, count, step=16, stopmode=24):
    out = []
    for i in range(count):
        o = main_off + i * step
        mode = mm.u32(o)
        if mode == stopmode:
            break
        fps = mm.u32(o + 4)
        ptr = mm.u64(o + 8)
        out.append((mode, fps, ptr, o))
    return out

rows = parse(0x20C4870, 80) + parse(0x20C4C50, 18)
print('total records', len(rows), 'modes', sorted(set(r[0] for r in rows)))
print('\n(id,5994) records:')
for mode, fps, ptr, o in rows:
    if fps == 5994:
        b = ptr - mm.BASE
        u16 = [mm.u16(b + i) for i in range(0, 40, 2)]
        print('id %2d fps %d rec file %#x body %#x PA %#x' % (mode, fps, o, b, mm.f2pa(b)))
        print('   u16', u16)
        print('   u32', [mm.u32(b + i) for i in range(0, 40, 4)])
print('\next blocks:')
for name, va in [('TG23', 0x11EAF4BC0), ('TG18', 0x11EAF6408), ('TG7', 0x11EAF71E8)]:
    f = va - mm.BASE
    print(name, hex(f), mm.D[f:f + 48].hex())
    print('   u16', [mm.u16(f + i) for i in range(0, 48, 2)])

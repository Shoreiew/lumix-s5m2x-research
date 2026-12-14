# -*- coding: utf-8 -*-
import sys, struct
sys.path.insert(0, r'work\modedeep')
import mm

print('=== 24-row id <-> slot mapping ===')
for i in range(24):
    p = mm.u64(0x20C4320 + 16 * i + 8)
    sf = p - mm.BASE
    dp = mm.u64(sf + 8)
    df = dp - mm.BASE
    big = mm.u64(df + 0x10)
    slot = (big - 0x10FA680B0) // 0x530
    print('id %2d slot %2d struct %#08x desc %#08x desc_idx %2d bigcfg %#012x desc+0x18 %#x desc+0x20 %#x' % (
        i, slot, sf, df, (df - 0x20C44B0) // 40, big, mm.u64(df + 0x18), mm.u64(df + 0x20)))

print('\n=== T0 reachability ===')
from collections import defaultdict
t0 = 0x209E810
reach = defaultdict(list)
for j in range(96):
    v = mm.u32(t0 + 4 * j)
    if v != 0xFFFFFFFF:
        reach[v].append(j)
for i in range(24):
    print('id %2d : %s' % (i, reach.get(i, [])))

print('\n=== ims preset tables ===')
# preset switch at 0x1DB73C0: 26 s16 offsets; target = 0x73CD08 + off*4 (per 342)
print('switch head:', [mm.s16(0x1DB73C0 + 2 * k) for k in range(26)])
for preset in range(26):
    off = mm.s16(0x1DB73C0 + 2 * preset)
    # descriptor table 0x1DB9D40: entries {u64 count, u64 ptr}; 342: preset 19 -> desc 0x1DB9DC0, 25 -> 0x1DB9D80
    # desc addr = 0x1DB9D40 + 16*preset ?
    dd = 0x1DB9D40 + 16 * preset
    cnt = mm.u64(dd); ptr = mm.u64(dd + 8)
    tf = ptr - mm.BASE
    mds = mm.u16(tf + 2) if cnt else -1
    print('preset %2d off %#06x desc %#x cnt %3d ptr %#012x file %#08x MDSEL %s' % (
        preset, off & 0xffff if off < 0 else off, dd, cnt, ptr, tf, mds))

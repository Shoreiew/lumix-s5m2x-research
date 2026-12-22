# -*- coding: utf-8 -*-
import sys, struct
sys.path.insert(0, r'work\modedeep')
import mm

def fields(b):
    return [struct.unpack_from('<H', b, o)[0] for o in range(0, 192, 2)]

s14 = mm.D[0x20C4260:0x20C4260 + 192]
n14 = open(r'work/recordpath/patchv4_payload.bin', 'rb').read()[0:192]
s18 = mm.D[0x20C3960:0x20C3960 + 192]
n18 = open(r'work/g1/g1_payload.bin', 'rb').read()[4:196]
f14s, f14n, f18s, f18n = map(fields, (s14, n14, s18, n18))

print('off    SDM14 s->n        SDM18 s->n        new14==new18?')
for i in range(96):
    off = 2 * i
    if f14s[i] != f14n[i] or f18s[i] != f18n[i]:
        same = 'SAME' if f14n[i] == f18n[i] else 'DIFF'
        print('%#04x   %5d -> %-5d   %5d -> %-5d   %s' % (off, f14s[i], f14n[i], f18s[i], f18n[i], same))

print('\nnew14 vs new18 differing fields (all):')
for i in range(96):
    if f14n[i] != f18n[i]:
        print('%#04x: %d vs %d' % (2 * i, f14n[i], f18n[i]))

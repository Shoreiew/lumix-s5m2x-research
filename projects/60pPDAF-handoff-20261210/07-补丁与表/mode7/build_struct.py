# -*- coding: utf-8 -*-
import sys, struct
sys.path.insert(0, r'work\modedeep')
import mm

S10 = 0x20C3F60
s = mm.D[S10:S10 + 192]
print('SDM10 stock 192B:', s.hex())
print('ptr +0x08', hex(mm.u64(S10 + 8)), '+0x68', hex(mm.u64(S10 + 0x68)), '+0x70', hex(mm.u64(S10 + 0x70)))

canon = open(r'work/g1/g1_payload.bin', 'rb').read()[4:196]
new = bytearray(canon)
new[0x08:0x10] = s[0x08:0x10]
new[0x68:0x70] = s[0x68:0x70]
new[0x70:0x78] = s[0x70:0x78]
print('\ncanonical 192B:', canon.hex())
print('\nnew SDM10 192B:', bytes(new).hex())

def fld(b):
    return [struct.unpack_from('<H', b, o)[0] for o in range(0, 192, 2)]
a, b = fld(s), fld(bytes(new))
print('\nchanged fields:')
for i in range(96):
    if a[i] != b[i]:
        print('  +0x%02x: %d -> %d' % (2 * i, a[i], b[i]))

print('\ngeometry check:')
g = fld(bytes(new))
print('H_win', g[0x14 // 2], 'H_start', g[0x16 // 2], 'V_start', g[0x18 // 2], 'V_win', g[0x1a // 2])
print('H_total', g[0x1e // 2], 'V_total', g[0x36 // 2], 'h', g[0x24 // 2], 'v', g[0x26 // 2])
print('Hact', g[0x3e // 2], 'Vact', g[0x40 // 2])
print('W=Hact*h =', g[0x3e // 2] * g[0x24 // 2])
print('H=Vact*v =', g[0x40 // 2] * g[0x26 // 2], ' 16:9 of W =', g[0x3e // 2] * g[0x24 // 2] * 9 / 16)
print('Hact=H_win-H_start?', g[0x3e // 2] == g[0x14 // 2] - g[0x16 // 2])
print('V_start+V_win =', g[0x18 // 2] + g[0x1a // 2], 'V_total =', g[0x36 // 2])

# -*- coding: utf-8 -*-
"""354 / mode7: build the 7-piece patch for SDM10 16:9 h=1 and verify byte-by-byte.

Pieces (5 descriptors):
  0 SDM10 struct 192B   file 0x20C3F60
  1 map[10]        1B    file 0x20BADD2
  2 TG(10,5994) linebase 4B file 0x20BDB4C (320 -> 200)
  3 VdOut[10]     44B    file 0x20BB438
  4 T0[46]         4B    file 0x209E8C8 (7 -> 10)
No-op by design (verified, not patched):
  descriptor[slot19] @0x20C47A8 already -> bigcfg 0x10FA6E340 / table 0x11EAF3140 / area 0x11EAF3120
  bigcfg[slot19] @0x10FA6E340: +0x0A/+0x2A expected 6104 = SDM10 native H_total (runtime verify)
"""
import sys, os, json, struct, hashlib
sys.path.insert(0, r'work\modedeep')
import mm

OUT = r'work\mode7'
S10 = 0x20C3F60

# ---------- 0) canonical 16:9 h1v3 struct = B'(SDM14) new == 339(SDM18) new except +0x08/+0x68/+0x70
canon = open(r'work/g1/g1_payload.bin', 'rb').read()[4:196]
stock10 = mm.D[S10:S10 + 192]
new10 = bytearray(canon)
new10[0x08:0x10] = stock10[0x08:0x10]   # SDM10 desc ptr
new10[0x68:0x70] = stock10[0x68:0x70]   # rounding hook 1
new10[0x70:0x78] = stock10[0x70:0x78]   # rounding hook 2

# ---------- 1) VdOut[10] 44B
V10 = 0x20BB438
vold = mm.D[V10:V10 + 44]
vnew = bytearray(vold)
struct.pack_into('<I', vnew, 0x14, 232)   # V_off  = V_start
struct.pack_into('<I', vnew, 0x18, 1136)  # V      = V_win-2
struct.pack_into('<I', vnew, 0x24, 232)   # V_off2 = V_start

pieces = [
    dict(name='SDM10_struct_16x9_h1v3', off=S10,          old=stock10,      new=bytes(new10)),
    dict(name='ims_map[10]_0x23_to_0x03', off=0x20BADD2, old=mm.D[0x20BADD2:0x20BADD3], new=bytes([0x03])),
    dict(name='TG10@5994_linebase_320_to_200', off=0x20BDB4C, old=mm.D[0x20BDB4C:0x20BDB50], new=struct.pack('<I', 200)),
    dict(name='VdOut[10]_V232_Vwin1136', off=V10,        old=vold,         new=bytes(vnew)),
    dict(name='T0[46]_7_to_10', off=0x209E8C8,           old=mm.D[0x209E8C8:0x209E8CC], new=struct.pack('<I', 10)),
]

# ---------- byte checks
payload = b''; expect = b''; desc = b''
for i, p in enumerate(pieces):
    assert p['old'] == mm.D[p['off']:p['off'] + len(p['old'])], 'expect mismatch ' + p['name']
    assert p['new'] != p['old'], 'new == expect ' + p['name']
    assert len(p['new']) == len(p['old'])
    pa = mm.f2pa(p['off'])
    desc += struct.pack('<QII', pa, len(p['new']), len(payload))
    payload += p['new']; expect += p['old']
    print('P%d %-38s file %#08x PA %#011x len %3d' % (i, p['name'], p['off'], pa, len(p['new'])))

ndesc = len(pieces)
assert ndesc <= 8
assert len(payload) == sum(len(p['new']) for p in pieces)
assert len(expect) == len(payload)
print('ndesc', ndesc, 'payload', len(payload), 'expect', len(expect))

open(os.path.join(OUT, 'm7_payload.bin'), 'wb').write(payload)
open(os.path.join(OUT, 'm7_expect.bin'), 'wb').write(expect)
open(os.path.join(OUT, 'm7_desc.bin'), 'wb').write(desc)

# ---------- apply locally & verify
img = bytearray(mm.D)
for p in pieces:
    img[p['off']:p['off'] + len(p['new'])] = p['new']
for p in pieces:
    assert img[p['off']:p['off'] + len(p['new'])] == p['new']

# geometry from patched struct
def u16(img, off): return struct.unpack_from('<H', img, off)[0]
g = {k: u16(img, S10 + o) for k, o in dict(Hwin=0x14, Hstart=0x16, Vstart=0x18, Vwin=0x1a,
      Htot=0x1e, Vtot=0x36, h=0x24, v=0x26, Hact=0x3e, Vact=0x40, cls=0x84, stride=0x88).items()}
print('patched SDM10:', g)
print('W=%d H=%d AR=%.5f' % (g['Hact'] * g['h'], g['Vact'] * g['v'], g['Hact'] * g['h'] / (g['Vact'] * g['v'])))
print('map[10]=%#x  TG10 lb=%d  T0[46]=%d' % (img[0x20BADD2], struct.unpack_from('<I', img, 0x20BDB4C)[0], struct.unpack_from('<I', img, 0x209E8C8)[0]))
print('VdOut[10]:', [struct.unpack_from('<I', img, V10 + 4 * k)[0] for k in range(11)])

# ---------- descriptor / bigcfg verification (no-op pieces)
d = 0x20C47A8
print('\n=== descriptor[slot19] @ %#x ===' % d)
for off in range(0, 40, 8):
    print('  +%#04x %#x' % (off, struct.unpack_from('<Q', img, d + off)[0]))
big10 = struct.unpack_from('<Q', img, d + 0x10)[0]
print('bigcfg10 =', hex(big10), 'PA', hex(big10 + 0x300000000))
print('  runtime check +0x0A PA %#x ; +0x2D PA %#x ; expect 6104 (0x17D8)' % (big10 + 0x300000000 + 0x0A, big10 + 0x300000000 + 0x2D))

# ---------- hashes / manifest
sha = lambda b: hashlib.sha256(b).hexdigest()
man = dict(tag='M7_SDM10_16x9_h1', ndesc=ndesc, payload_len=len(payload),
           payload_sha256=sha(payload), expect_sha256=sha(expect), desc_sha256=sha(desc),
           pieces=[dict(idx=i, name=p['name'], file=hex(p['off']), pa=hex(mm.f2pa(p['off'])),
                        len=len(p['new']), old_hex=p['old'].hex(), new_hex=p['new'].hex())
                   for i, p in enumerate(pieces)])
open(os.path.join(OUT, 'm7.json'), 'w', encoding='utf-8').write(json.dumps(man, ensure_ascii=False, indent=2))
print('\nsha256 payload', man['payload_sha256'])
print('sha256 expect ', man['expect_sha256'])
print('sha256 desc   ', man['desc_sha256'])

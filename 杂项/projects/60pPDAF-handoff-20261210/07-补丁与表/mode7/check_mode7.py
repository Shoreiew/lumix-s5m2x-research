# -*- coding: utf-8 -*-
"""Independent check of work\\mode7 artifacts (does not import the builder)."""
import struct, hashlib, sys
FW = r'work/compress_pr_app.bin'
D = open(FW, 'rb').read()
BASE = 0x11CA36000
PAD = 0x300000000

desc = open(r'work/mode7/m7_desc.bin', 'rb').read()
pay = open(r'work/mode7/m7_payload.bin', 'rb').read()
exp = open(r'work/mode7/m7_expect.bin', 'rb').read()

spec = [  # (name, file offset, length)
    ('SDM10 struct', 0x20C3F60, 192),
    ('map[10]', 0x20BADD2, 1),
    ('TG10@5994 linebase', 0x20BDB4C, 4),
    ('VdOut[10]', 0x20BB438, 44),
    ('T0[46]', 0x209E8C8, 4),
]
n = len(desc) // 16
print('ndesc = %d (<=8: %s)' % (n, n <= 8))
assert n == 5
sum_len = 0
ok = True
for i in range(n):
    dst, ln, off = struct.unpack_from('<QII', desc, 16 * i)
    f = dst - PAD - BASE
    sum_len += ln
    e = D[f:f + ln]
    p = pay[off:off + ln]
    flag_exp = (e == exp[off:off + ln])
    flag_new = (p != e)
    print('P%d %-22s dst=%#011x file=%#08x len=%3d off=%3d expect==bin:%s new!=expect:%s'
          % (i, spec[i][0], dst, f, ln, off, flag_exp, flag_new))
    ok = ok and flag_exp and flag_new and (f == spec[i][1]) and (ln == spec[i][2])
print('sum(len) =', sum_len, 'payload =', len(pay), 'expect =', len(exp))
print('all checks:', ok and sum_len == len(pay) == len(exp))
sha = lambda b: hashlib.sha256(b).hexdigest()
print('sha256 payload', sha(pay))
print('sha256 expect ', sha(exp))
print('sha256 desc   ', sha(desc))

# apply and final sanity
img = bytearray(D)
o = 0
for i in range(n):
    dst, ln, off = struct.unpack_from('<QII', desc, 16 * i)
    f = dst - PAD - BASE
    img[f:f + ln] = pay[off:off + ln]
print('patched map[10] =', img[0x20BADD2])
print('patched TG lb   =', struct.unpack_from('<I', img, 0x20BDB4C)[0])
print('patched T0[46]  =', struct.unpack_from('<I', img, 0x209E8C8)[0])
print('patched VdOut   =', [struct.unpack_from('<I', img, 0x20BB438 + 4 * k)[0] for k in range(11)])
print('patched SDM10 geometry =', [struct.unpack_from('<H', img, 0x20C3F60 + x)[0] for x in (0x14, 0x16, 0x18, 0x1a, 0x1e, 0x36, 0x24, 0x26, 0x3e, 0x40)])

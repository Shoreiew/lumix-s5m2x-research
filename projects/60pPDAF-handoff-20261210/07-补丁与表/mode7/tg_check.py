# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r'work\modedeep')
import mm

pay = open(r'work/recordpath/patchv4_payload.bin', 'rb').read()
tg_new = pay[196:236]
print('B TG payload 40B:', tg_new.hex())
for name, off in [('stock body 0x20BD3B8 (SDM2/14)', 0x20BD3B8),
                  ('TG23 body 0x20BD4F8', 0x20BD4F8),
                  ('TG7 body 0x20BD868', 0x20BD868),
                  ('TG18 body 0x20BD7D0?', 0x20BD7D0)]:
    b = mm.D[off:off + 40]
    print('%-30s %s  same=%s' % (name, b.hex(), b == tg_new))
    print('   u16:', [mm.u16(off + i) for i in range(0, 40, 2)])
    print('   u32:', [mm.u32(off + i) for i in range(0, 40, 4)])

"""Execute the three GMAL writers with record 89's curve bytes and dump register words."""
import csv
import struct
import sys

from unicorn import UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_MEM_WRITE, Uc
from unicorn.arm64_const import (UC_ARM64_REG_LR as LR, UC_ARM64_REG_PC as PC,
                               UC_ARM64_REG_SP as SP, UC_ARM64_REG_X0 as X0,
                               UC_ARM64_REG_X1 as X1)
from dispatch611 import put, read
from selector import BASE, IN, image

WRITERS = [('GMALX', 0x11C2E70, 0x2400, 25),
           ('GMALY', 0x11C3000, 0x2480, 25),
           ('GMALR', 0x11C3190, 0x2500, 25)]
MMIO = 0x16300000
REC89 = 0x1E8BBC0


class W:
    def __init__(self):
        self.app = image('work/s1m2e_base/decrypted/S1M2E/_views/app.bin', 'f740fec0febba3ae')
        self.vm = u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        u.mem_map(BASE, (len(self.app)+4095) & ~4095, 5)
        u.mem_write(BASE, self.app)
        u.mem_map(MMIO, 0x20000, 3)
        u.mem_map(IN, 0x40000, 7)
        self.writes = []
        u.hook_add(UC_HOOK_MEM_WRITE, self.cap, begin=MMIO, end=MMIO+0x1FFFF)

    def cap(self, u, kind, addr, size, val, user):
        self.writes.append((addr, size, val & ((1 << (8*size))-1)))

    def run(self, entry, src):
        u = self.vm
        u.mem_write(IN, bytes(0x400))
        u.mem_write(IN, bytes(src))
        self.writes = []
        stop = IN+0x30000
        sp = IN+0x38000
        u.mem_write(sp, struct.pack('<Q', stop))   # epilogue pops x30 from stack
        u.reg_write(SP, sp)
        u.reg_write(X0, 0)         # idx
        u.reg_write(X1, IN)        # source
        u.reg_write(LR, stop)
        u.emu_start(BASE+entry, stop, count=5000)
        assert u.reg_read(PC) == stop


def main():
    w = W()
    curve = struct.unpack_from('<98H', w.app, REC89+12)
    xs, ys = curve[:49], curve[49:]
    src = struct.pack('<50H', *(list(ys)+[0]))
    rows = []
    for name, entry, first, n in WRITERS:
        w.run(entry, src)
        got = [v for a, s, v in w.writes if first <= a-MMIO < first+4*n]
        assert len(got) == n, (name, len(got))
        exp = list(struct.unpack('<25I', src[:100]))
        if name == 'GMALR':
            pairs = struct.unpack('<50h', src[:100])
            exp = [(pairs[2*i+1] << 16) | (pairs[2*i] & 0xFFFF) for i in range(25)]
        print('%s: %d words, first=%#x last=%#x match=%s' %
              (name, len(got), got[0], got[-1], got == exp), file=sys.stderr)
        assert got == exp, name
        for i, v in enumerate(got):
            rows.append([name, i, hex(first+4*i), hex(v)])
    # 记录 89 的结点直接摊开，便于人工核对
    print('record89 x[0:5]=%s y[0:5]=%s x[-3:]=%s y[-3:]=%s' %
          (xs[:5], ys[:5], xs[-3:], ys[-3:]), file=sys.stderr)
    with open('arrilogc3/paired/gmal_writes_s1m2e.csv', 'w', newline='') as f:
        wr = csv.writer(f, lineterminator='\n')
        wr.writerow(['group', 'index', 'reg_addr', 'word'])
        wr.writerows(rows)
    print('PASS: 3 writers are pure copy/pack; words == curve bytes (GMALR packs 2x s16)',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

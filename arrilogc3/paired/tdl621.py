"""TDL input-domain evidence: table structure + executed TDLCNTL/OFST/GAIN packing."""
import struct
import sys

import numpy as np
from unicorn import UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_MEM_WRITE, Uc
from unicorn.arm64_const import (UC_ARM64_REG_LR as LR, UC_ARM64_REG_PC as PC,
                               UC_ARM64_REG_SP as SP, UC_ARM64_REG_X0 as X0,
                               UC_ARM64_REG_X1 as X1)
from dispatch611 import put, read
from selector import BASE, IN, image

SETTER = 0x11BC560
MMIO = 0x16300000
PLANES = {10: 0x21B7A60, 37: 0x2161480}


def table_check(app):
    out = {}
    for tag, off in PLANES.items():
        d = np.frombuffer(app, '<u4', 4913*3, off).reshape(3, -1).T.astype(np.int64)
        assert d.min() == 0 and d.max() == 2**21-1, (tag, int(d.min()), int(d.max()))
        diag = d[np.arange(17)*307]
        step = 2**17
        assert np.abs(diag-np.arange(17)[:, None]*step).max() <= 1, (tag, diag[:3])
        out[tag] = diag[:, 0].tolist()
    return out


def main():
    app = image('work/s1m2e_base/decrypted/S1M2E/_views/app.bin', 'f740fec0febba3ae')
    diag = table_check(app)
    print('gray diagonal (both tables) = k*131072, max 2^21-1', file=sys.stderr)
    print('V-Log diag first/last:', diag[10][:3], diag[10][-1], file=sys.stderr)

    vm = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    vm.mem_map(BASE, (len(app)+4095) & ~4095, 5)
    vm.mem_write(BASE, app)
    vm.mem_map(MMIO, 0x20000, 3)
    vm.mem_map(0x118A93000, 0x2000, 3)   # 影子数组 [0x11BC628]
    vm.mem_map(IN, 0x40000, 7)
    writes = []
    vm.hook_add(UC_HOOK_MEM_WRITE, lambda u, k, a, s, v, d: writes.append((a, s, v)),
                begin=MMIO, end=MMIO+0x1FFFF)
    # 参数结构：+0 bit0, +1 bit1, +2 u16(14b) offset, +4 u8 gain低, +6 u16 gain高
    buf = bytearray(16)
    buf[0], buf[1] = 1, 1                 # TDLCNTL0 bit0 / 影子数组 bit8
    struct.pack_into('<H', buf, 2, 0x1234)  # TDLOFST 低 14 位
    buf[4] = 0x5A                          # TDLGAIN 低字节
    struct.pack_into('<H', buf, 6, 0xBEEF)  # TDLGAIN 高 16 位
    params = bytes(buf)
    vm.mem_write(IN, params + bytes(0x40))
    sp = IN+0x38000
    vm.mem_write(sp, struct.pack('<Q', IN+0x30000))
    vm.reg_write(SP, sp)
    vm.reg_write(X0, 0)
    vm.reg_write(X1, IN)
    vm.reg_write(LR, IN+0x30000)
    vm.emu_start(BASE+SETTER, IN+0x30000, count=5000)
    assert vm.reg_read(PC) == IN+0x30000
    regs = {a-MMIO: v for a, s, v in writes}
    ctl0, ofst, gain = regs.get(0x110), regs.get(0x118), regs.get(0x11C)
    print('TDLCNTL0=%#x TDLOFST=%#x TDLGAIN=%#x' % (ctl0, ofst, gain), file=sys.stderr)
    assert ctl0 == 1, hex(ctl0)
    assert ofst == 0x1234 & 0x3FFF, hex(ofst)
    assert gain == (0xBEEF << 16) | 0x5A, hex(gain)
    print('PASS: LUT is 17^3 over a 21-bit domain (step 2^17); OFST=14b, GAIN=(u16<<16)|u8',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

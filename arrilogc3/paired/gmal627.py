"""627: record 89 -> ctx -> gamma setter -> param block, verified byte-exact (with Yb branch)."""
import struct
import sys

from unicorn import UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X1 as X1
from weight610 import Audit
from selector import BASE, CTX

REC89 = 0x1E8BBC0
SEEDS = (0x5B2D305B, 0x9A1B2ABA, 0x219C529B, 0x911E8A2B)


def main():
    a = Audit()
    curve = struct.unpack_from('<98H', a.app, REC89+12)
    xs, ys = list(curve[:49]), list(curve[49:])
    state = {'dst': None}

    def inject(u, pc, size, user):
        u.mem_write(CTX+0x10A, struct.pack('<49H', *xs))
        u.mem_write(CTX+0x16C, struct.pack('<49H', *ys))

    def grab(u, pc, size, user):
        state['dst'] = u.reg_read(X1)

    a.vm.hook_add(UC_HOOK_CODE, inject, begin=BASE+0x8B4E70, end=BASE+0x8B4E70)
    a.vm.hook_add(UC_HOOK_CODE, grab, begin=BASE+0x8B54CC, end=BASE+0x8B54CC)
    x, y, w = a.kelvin(4000)
    a.replay('MON', x, y, w, 37)

    dst = state['dst']
    assert dst is not None
    mem = a.vm.mem_read
    got_x = struct.unpack('<49H', mem(dst+0x12A, 98))
    got_y = struct.unpack('<49H', mem(dst+0x18C, 98))
    yb = struct.unpack('<49H', mem(dst+0x66, 98))
    seeds = struct.unpack('<4I', mem(dst+0x254, 16))
    eep = a.eep[0x1427E] | (a.eep[0x1427F] << 8)

    print('param block @ %#x ; eep+0x1427E=%#x' % (dst, eep), file=sys.stderr)
    print('X copy==record X:', got_x == tuple(xs), file=sys.stderr)
    print('Y copy==record Y:', got_y == tuple(ys), file=sys.stderr)
    print('ctl=[%d,%#x,%d] seeds ok=%s Yb zero=%s' %
          (mem(dst, 1)[0], mem(dst+1, 1)[0], mem(dst+2, 1)[0],
           seeds == SEEDS, set(yb) == {0}), file=sys.stderr)
    assert got_x == tuple(xs) and got_y == tuple(ys)
    assert mem(dst, 1)[0] == 1 and mem(dst+1, 1)[0] == 0x0D
    assert mem(dst+2, 1)[0] == (0 if eep == 0x20 else 1)
    assert seeds == SEEDS
    assert set(yb) == {0}            # eep==0x20 ⇒ Yb 跟随 GMAL，独立表不写
    assert struct.unpack('<H', mem(dst+0x250, 2))[0] == 0
    print('PASS: record89 -> setter -> param block byte-exact; Yb branch matches eep==0x20',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

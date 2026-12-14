"""631: eep+0x1427E controls the Yb branch (executed both ways)."""
import struct
import sys

from unicorn import UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X1 as X1
from weight610 import Audit
from selector import BASE, CTX, PARAM

REC89 = 0x1E8BBC0


def run(eep_value):
    a = Audit()
    a.vm.mem_write(PARAM+0x1427E, struct.pack('<H', eep_value))
    curve = struct.unpack_from('<98H', a.app, REC89+12)
    xs, ys = list(curve[:49]), list(curve[49:])
    st = {'dst': None}

    def inj(u, pc, size, user):
        u.mem_write(CTX+0x10A, struct.pack('<49H', *xs))
        u.mem_write(CTX+0x16C, struct.pack('<49H', *ys))

    a.vm.hook_add(UC_HOOK_CODE, inj, begin=BASE+0x8B4E70, end=BASE+0x8B4E70)
    a.vm.hook_add(UC_HOOK_CODE, lambda u, pc, s, d: st.__setitem__('dst', u.reg_read(X1)),
                  begin=BASE+0x8B54CC, end=BASE+0x8B54CC)
    x, y, w = a.kelvin(4000)
    a.replay('MON', x, y, w, 37)
    dst = st['dst']
    mem = a.vm.mem_read
    return (dst, mem(dst, 3), struct.unpack('<49H', mem(dst+0x12A, 98)),
            struct.unpack('<49H', mem(dst+0x18C, 98)),
            struct.unpack('<49H', mem(dst+0x66, 98)), xs, ys)


def main():
    for eep in (0x20, 0x00):
        dst, ctl, gx, gy, yb, xs, ys = run(eep)
        want_yb = tuple([0]*49) if eep == 0x20 else tuple(min(v, 0x3FF) for v in ys)
        print('eep=%#04x dst[2]=%d X=%s Y=%s Yb_ok=%s' %
              (eep, ctl[2], gx == tuple(xs), gy == tuple(ys), yb == want_yb), file=sys.stderr)
        assert gx == tuple(xs) and gy == tuple(ys)
        assert ctl[2] == (0 if eep == 0x20 else 1)
        assert yb == want_yb
    print('PASS: eep+0x1427E selects Yb path (0x20=follow GMAL, else independent+clamp)',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

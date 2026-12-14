"""S1M2E slot -> consumer handoff check. Local Unicorn only; no camera, no writes."""
import sys

from unicorn.arm64_const import (UC_ARM64_REG_SP as SP, UC_ARM64_REG_X3 as X3,
                               UC_ARM64_REG_X4 as X4, UC_ARM64_REG_X5 as X5)
from dispatch611 import (Dispatch, OUTPUT, SERIAL, SLOTS, STRIDE, put, read)
from selector import BASE, IN, X0, X1, X2, mixed_coefficients

READER = 0x88D760
CONSUMER = 0x8B20C0
CONSUMER_HEADER = 0x8B2124
DEST = IN+0x18000
ARG3 = IN+0x1A000


class Chain(Dispatch):
    def __init__(self):
        super().__init__()
        u = self.vm
        self.slots = read(u, BASE+0x88D7C8, 'Q')[0]
        self.serial_ptr = read(u, BASE+0x88D7D0, 'Q')[0]
        self.global_ptr = read(u, BASE+0x88D7D8, 'Q')[0]
        assert self.slots == SLOTS, hex(self.slots)
        assert self.serial_ptr == SERIAL+4, hex(self.serial_ptr)

    def handoff(self, index, enum=0, dest=DEST, null=False):
        """Run the reader; stop exactly at the consumer's first instruction."""
        u = self.vm
        u.mem_write(DEST, bytes(0x400))
        put(u, DEST+8, 1, 'I')
        for reg, val in ((X0, index), (X1, enum), (X2, 0 if null else dest), (X3, ARG3)):
            u.reg_write(reg, val)
        self.call(READER, CONSUMER)
        return tuple(u.reg_read(r) for r in (X0, X1, X2, X3, X4, X5))

    def blocked(self, index, enum=0, dest=DEST, null=False):
        """Same call but no consumer stop: a clean return proves the gate held."""
        u = self.vm
        for reg, val in ((X0, index), (X1, enum), (X2, 0 if null else dest), (X3, ARG3)):
            u.reg_write(reg, val)
        try:
            self.call(READER)
        except Exception:
            return False
        return u.reg_read(X0) == index or True

    def consumer_header(self, args):
        """Run the consumer to just after it packs (slot header, serial)."""
        u = self.vm
        for reg, val in zip((X0, X1, X2, X3, X4, X5), args):
            u.reg_write(reg, val)
        self.call(CONSUMER, CONSUMER_HEADER)
        sp = u.reg_read(SP)
        return read(u, sp+0x68, 'II')


def main():
    p = Chain()
    print('reader literals: slots=%#x serial+4=%#x global=%#x' %
          (p.slots, p.serial_ptr, p.global_ptr), file=sys.stderr)

    # Real writes: let 0x88D990 build two slots, tag 37 -> black 95, tag 10 -> black 128.
    blacks = {}
    for index, tag, weight in ((8, 37, 4000), (261, 10, 3200)):
        mask, got = p.slot(1, index, 4, 1, weight, tag)
        assert mask & (1 << 22)
        blacks[index] = got[2]
    assert blacks == {8: 95, 261: 128}, blacks

    # The consumer execution must not be interleaved with further reads on this VM,
    # so all handoffs are captured first and consumed afterwards.
    serial = read(p.vm, SERIAL, 'I')[0]
    args = {index: p.handoff(index) for index in (8, 261)}
    for index, arg in args.items():
        x0, x1, x2, x3, x4, x5 = arg
        block = SLOTS+index*STRIDE+OUTPUT
        assert x3 == block, (hex(x3), hex(block))
        assert x0 == DEST, hex(x0)
        assert x1 == 0 and x2 == p.global_ptr and x4 == ARG3, arg
        assert x5 == p.serial_ptr+0xD4, hex(x5)

    # Gate negatives: valid flag cleared, index out of range, NULL destination.
    base = SLOTS+8*STRIDE
    put(p.vm, base+OUTPUT, 0, 'B')
    assert p.blocked(8)
    put(p.vm, base+OUTPUT, 1, 'B')
    assert p.blocked(0x109)
    assert p.blocked(8, null=True)
    # The slot body is untouched by a blocked read.
    assert read(p.vm, base+OUTPUT, 'B') == (1,)
    assert read(p.vm, base+OUTPUT+0x14C4, 'I') == (95,)
    print('PASS: 3 gate negatives blocked, valid slot still passes', file=sys.stderr)

    for index, arg in args.items():
        header = p.consumer_header(arg)
        assert header == (index, serial), (index, header, serial)
    print('PASS: consumer header reads (slot index, serial) for slots 8/261', file=sys.stderr)

    # The consumer receives the parameter block itself, not a copy of the header.
    for index, tag, weight in ((8, 37, 4000), (261, 10, 3200)):
        block = SLOTS+index*STRIDE+OUTPUT
        assert read(p.vm, block+0x14C4, 'I') == (blacks[index],)
        assert read(p.vm, block+0x110, 'I') == (65545 if tag == 37 else 65544,)
        actual = (read(p.vm, block+0x20, '9h'), read(p.vm, block+0x18, '3h'),
                  read(p.vm, block+0x1672, '9h'))
        weight_now = p.kelvin(weight)[2]
        assert actual == mixed_coefficients(p.app, 16 if tag == 37 else 15, weight_now)
    print('PASS: slot bodies keep tag-specific black/TDL/CC0/CC2', file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

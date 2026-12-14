"""Follow 0x8B20C0 to return: what it reads from the slot, what it writes where."""
import sys

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm64_const import UC_ARM64_REG_SP as SP, UC_ARM64_REG_X3 as X3, UC_ARM64_REG_X4 as X4
from chain612 import ARG3, DEST, Chain
from dispatch611 import OUTPUT, SLOTS, STRIDE, read, put
from selector import BASE, X0, X1, X2

CONSUMER = 0x8B20C0
END = 0x8B2AE0


class Run(Chain):
    def __init__(self):
        super().__init__()
        self.seen = []
        self.mmio = []
        self.exit = None
        self.active = False
        self.vm.hook_add(UC_HOOK_MEM_READ, self.read_slot)
        self.vm.hook_add(UC_HOOK_MEM_WRITE, self.write_mmio, begin=0x16000000, end=0x17000000)
        self.vm.hook_add(UC_HOOK_CODE, self.boundary, begin=BASE, end=BASE+0x2000000)

    def boundary(self, u, pc, size, user):
        if not self.active:
            return
        if self.exit is None and not (CONSUMER <= pc-BASE < END):
            self.exit = pc-BASE
            u.emu_stop()

    def write_mmio(self, u, kind, addr, size, value, user):
        self.mmio.append((addr, size, value))

    def read_slot(self, u, kind, addr, size, value, user):
        base = self.block
        if base <= addr < base+0x3000:
            self.seen.append((addr-base, size))

    def prepare(self, index, tag, kelvin):
        self.block = SLOTS+index*STRIDE+OUTPUT
        self.slot(1, index, 4, 1, kelvin, tag)
        return self.handoff(index)

    def consume(self, index, args):
        u = self.vm
        u.mem_write(DEST, bytes(0x400))
        put(u, DEST+8, 1, 'I')       # container kind checked at 0x8B20D4
        put(u, DEST+0x14, 2, 'I')    # 0x8B2260 asserts this equals 2
        u.mem_write(ARG3, bytes(0x1000))
        self.seen, self.mmio, self.exit, self.active = [], [], None, True
        for reg, val in zip((X0, X1, X2, X3, X4), args):
            u.reg_write(reg, val)
        u.emu_start(BASE+CONSUMER, 0, count=100000)
        self.active = False
        return dict(exit=self.exit, reads=sorted({o for o, _ in self.seen}), mmio=self.mmio)


def main():
    p = Run()
    jobs = [(8, 37, 4000, 65545, 95), (261, 10, 3200, 65544, 128)]
    # Handoffs first: a consumer run must not be interleaved with reader calls on this VM.
    args = {j[0]: p.prepare(j[0], j[1], j[2]) for j in jobs}
    for index, tag, kelvin, block, black in jobs:
        p.block = SLOTS+index*STRIDE+OUTPUT
        out = p.consume(index, args[index])
        print('slot %d: exit %#x reads %s mmio %d' %
              (index, out['exit'] or 0, ['%#x'%x for x in out['reads']], len(out['mmio'])),
              file=sys.stderr)
        assert out['exit'] == 0x88D200, hex(out['exit'] or 0)
        assert not out['mmio'], out['mmio']
        assert 0x4 in out['reads'], out['reads']
        assert 0x14C4 not in out['reads'], 'black read in executed prefix'
        assert read(p.vm, p.block+0x110, 'I') == (block,)
        assert read(p.vm, p.block+0x14C4, 'I') == (black,)
    print('PASS: consumer prefix reads slot serial only; no black, no MMIO; first call 0x88D200',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

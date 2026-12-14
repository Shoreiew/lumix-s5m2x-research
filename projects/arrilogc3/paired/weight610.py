"""Local S1M2E AWB coefficient audit. Run from the workspace root without -O."""
import argparse
import csv
import struct
import sys
from bisect import bisect_right

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm64_const import (UC_ARM64_REG_X19 as X19, UC_ARM64_REG_X20 as X20,
                               UC_ARM64_REG_X23 as X23, UC_ARM64_REG_X24 as X24,
                               UC_ARM64_REG_X25 as X25)
from compare609 import S5Builder, S5
from selector import (BASE, CTX, END, IN, LR, OUT, PC, SP, STACK, STYLE, X0, X1,
                      X2, X21, X28, Pipeline, mixed_coefficients)

FRAME = STACK + 0x8000
AWB = 0x117A480D0
REC = IN + 0x8000
WEIGHT = CTX + 0x258
K_TABLE = BASE + 0x1E772C0
COEFF = [(987, 107), (1712, 256), (2054, 512), (2149, 714), (2183, 848), (2294, 1387)]


def read(u, addr, fmt='H'):
    return struct.unpack('<' + fmt, u.mem_read(addr, struct.calcsize('<' + fmt)))


def put(u, addr, value, fmt='H'):
    u.mem_write(addr, struct.pack('<' + fmt, value))


def tables(u, kt, ct):
    points = []
    for i in range(27):
        k, r, a, b = read(u, kt + 24*i, 'IIQQ')
        assert r == (65_536_000_000 + k//2)//k
        points.append((k, r, read(u, a)[0], read(u, b)[0]))
    knots = []
    for i in range(6):
        addr, w = read(u, ct + 16*i, 'QH')
        knots.append((read(u, addr)[0], w))
    assert knots == COEFF
    return points


def predict_xy(points, k):
    # The endpoints are extrapolated using the nearest interval, then clamped.
    i = min(25, max(0, bisect_right([p[0] for p in points], k)-1))
    (_, r0, *a), (_, r1, *b) = points[i:i+2]
    r = (65_536_000_000 + k//2)//k
    d = r0-r1
    return tuple(min(4096, max(0, y + ((x-y)*(r-r1)+d//2)//d)) for x,y in zip(a,b))


def predict_weight(coord):
    for (x, a), (y, b) in zip(COEFF, COEFF[1:]):
        if coord < y:
            return a + (max(0, coord-x)*(b-a) + (y-x)//2)//(y-x)
    return COEFF[-1][1]


class Audit(Pipeline):
    def __init__(self):
        super().__init__()
        u = self.vm
        # Synthetic globals: AWB state, logging disabled, REC control inputs.
        for page in (0x117A80000, AWB & ~4095, 0x10F8B0000, 0x10F8F0000, 0x117D8B000):
            u.mem_map(page, 4096)
        u.mem_map(0x117A7D000, 0x3000)
        self.call(0x4831A0, 0x483234)
        assert read(u, 0x117A80850 + 0x58, 'Q') == (K_TABLE,)
        assert read(u, BASE+0xA52138, 'Q') == (AWB,)
        self.events = []
        for addr in (REC+10, WEIGHT, FRAME+0x11C):
            u.hook_add(UC_HOOK_MEM_WRITE, self.record, begin=addr, end=addr+1)
        u.hook_add(UC_HOOK_MEM_READ, self.record, begin=WEIGHT, end=WEIGHT+1)

    def record(self, u, kind, addr, size, val, user):
        assert size == 2
        if kind == UC_MEM_READ:
            val = read(u, addr)[0]
        self.events.append((u.reg_read(PC)-BASE, val & 65535))

    def kelvin(self, k):
        u = self.vm
        u.reg_write(X21, IN)
        put(u, IN+0x34, k)
        self.call(0xA527F8, 0xA52818)
        return (*read(u, FRAME+0x7C, 'HH'), read(u, FRAME+0x358)[0])

    def rec_inner(self, first, second):
        # Synthetic call frame at 47DB40. Mode 7 reads the Q16 cached pair.
        # The complete 47ADF0 runs with the actual calibration table, including
        # its auxiliary gain and reverse temperature computations.
        u = self.vm
        for offset in (0x78C, 0x8B4):
            u.reg_write(X0, FRAME+offset)
            self.call(0x4711A0)
        u.reg_write(X19, REC)
        u.reg_write(X28, BASE+0x47E000)
        u.reg_write(X23, BASE+0x47E000)
        u.reg_write(X24, IN+0x1800)
        put(u, 0x117A80198, IN+0x2000, 'Q')
        put(u, FRAME+0xA0, FRAME+0x10C, 'Q')
        put(u, FRAME+0x2E8+0x5A4, 7, 'I')
        put(u, FRAME+0x2E8+0x4C0, K_TABLE, 'Q')
        put(u, FRAME+0x2E8+0x5E0, read(u,0x117A80850+0x50,'Q')[0], 'Q')
        put(u, 0x117A7D3E0, first << 16, 'I')
        put(u, 0x117A7D3E4, second << 16, 'I')
        self.call(0x47DB40, 0x47DBA8)
        assert read(u, REC, 'HH') == (first, second)

    def replay(self, route, first, coord, w, tag):
        # Recreate the 609 style selection without injecting a value at CTX+258.
        u = self.vm
        u.mem_write(IN, bytes(0x50000))
        self.curves, self.writes, self.events = [], [], []
        self.descriptor = self.gamma_type = None
        if route.startswith('REC'):
            # 3E4334 calls 51A9A0. Supply its +BF input, keep unrelated
            # request fields zero and run its two selector calls in order.
            put(u, IN+0xBF, tag, 'B')
            u.reg_write(X19, IN)
            u.reg_write(X20, STYLE)
            self.call(0x51A9E0, 0x51AA38)
            assert read(u, FRAME+0x27, 'B') == (tag,)
            self.call(0x51AAFC, 0x51AB30)
        else:
            put(u, IN+4, tag, 'B')
            u.reg_write(X0, IN)
            u.reg_write(X1, IN+0x2000)
            u.reg_write(X2, STYLE)
            self.call(0x51A730)
        u.reg_write(X21, STYLE)
        u.reg_write(X28, CTX)
        self.call(0xA50B30, 0xA50B40)
        style, black, desc, block = {37:(16,95,101,65545), 10:(15,128,65,65544)}[tag]
        assert read(u, CTX+0x1CE, 'B') == (style,) and self.descriptor == desc
        assert self.gamma_type == (27 if tag==37 else 19)
        assert self.curves == [0x1E8BBC0 if tag==37 else 0x1E8DD10]*4
        if route == 'MON':
            put(u, AWB+0x2AC, coord)
            put(u, FRAME+0x68, BASE+0xA52000, 'Q')
            self.call(0xA50CA4, 0xA50CE0)
            expected = [(0xA50CDC, w)]
        elif route == 'indirect':
            put(u, FRAME+0x78, WEIGHT, 'Q')  # saved x7 in 47F370
            put(u, FRAME+0x92, coord)
            self.call(0x47F6E4, 0x47F6F4)
            expected = [(0x47F6F0, w)]
        elif route in ('REC2', 'REC6'):
            # req=6, bit 4 set: complete function keeps 512. req=2: stop at
            # the call, then resume at the AWB inner call with a synthetic frame.
            keep = route == 'REC6'
            put(u, IN+0x458, 6 if keep else 2, 'I')
            put(u, 0x117D887F8+0x2F15, 16, 'B')
            u.reg_write(X0, IN)
            u.reg_write(X1, STYLE)
            u.reg_write(X2, REC)
            self.call(0x483510, None if keep else 0x47D550)
            expected = [(0x4835E4, 512)]
            if keep:
                w = 512
            else:
                assert u.reg_read(X2) == REC
                self.rec_inner(first, coord)
                expected += [(0x47AED4, w), (0x47DB7C, w)]
            assert read(u, REC+10) == (w,)
            u.reg_write(X25, IN)
            u.reg_write(X28, CTX)
            put(u, FRAME+0xC0, REC, 'Q')
            self.call(0xA51564, 0xA51594)
            expected.append((0xA51590, w))
        else:
            raise ValueError(route)
        assert self.events == expected, (route, self.events, expected)
        assert read(u, WEIGHT) == (w,)
        u.reg_write(X0, CTX)
        u.reg_write(X1, IN+0x4000)
        u.reg_write(X2, OUT)
        self.call(0x8B4E70)
        assert self.events == expected + [(0x8B4EF8, w)], self.events
        assert read(u, WEIGHT) == (w,)
        assert read(u, OUT+0x14C4, 'I') == (black,) and read(u, OUT+0x110, 'I') == (block,)
        assert read(u, OUT+0x108, 'B') == (1,)
        actual = read(u, OUT+0x20,'9h'), read(u, OUT+0x18,'3h'), read(u, OUT+0x1672,'9h')
        assert actual == mixed_coefficients(self.app, style, w), (route, tag, w, actual)
        return actual


def run(csv_output):
    p, s = Audit(), S5Builder().vm
    s.mem_map(0x115D07000, 4096)  # logging disabled
    points = tables(p.vm, K_TABLE, read(p.vm, BASE+0x4839F0,'Q')[0])
    other = tables(s, S5+0x1CB8398, read(s, S5+0x4436D8,'Q')[0])
    assert points == other
    print('PASS: 27 AWB nodes, both coordinates identical', file=sys.stderr)
    for coord in range(4097):
        p.vm.reg_write(X0, coord)
        p.call(0x4838D0)
        s.reg_write(X0, coord)
        s.reg_write(SP, FRAME)
        s.reg_write(LR, END)
        s.emu_start(S5+0x4435C0, END, count=1000)
        assert s.reg_read(PC) == END
        assert p.vm.reg_read(X0) == s.reg_read(X0) == predict_weight(coord), coord
    print('PASS: 4097 coordinates, two CPU functions and independent formula', file=sys.stderr)
    rows = []
    for k in range(1000, 15001):
        x,y,w = p.kelvin(k)
        assert (x,y) == predict_xy(points,k), (k,x,y,predict_xy(points,k))
        assert w == predict_weight(y), (k,y,w)
        rows.append((k,x,y,w,min(256,max(0,w-256))))
    assert all(a[4] <= b[4] for a,b in zip(rows, rows[1:]))
    bounds = (max(r[0] for r in rows if r[4]==0), min(r[0] for r in rows if r[4]==256),
              len({r[4] for r in rows}))
    assert bounds == (3259, 4996, 257)
    print('PASS: 14001 Kelvin inputs. A last, B first, distinct effective weights:', *bounds, file=sys.stderr)
    # Quantized matrices cannot uniquely identify the input weight.
    for tag, expected in [(37,(110,91,171,258,510)), (10,(36,1,36,263,504))]:
        samples = {}
        for _,x,y,w,mix in rows:
            if mix not in samples:
                samples[mix] = p.replay('MON', x, y, w, tag)
        stats = (len({v[0] for v in samples.values()}), len({v[2] for v in samples.values()}),
                 len(set(samples.values())), max(i+256 for i,v in samples.items() if v==samples[0]),
                 min(i+256 for i,v in samples.items() if v==samples[256]))
        assert stats == expected
        print('tag, distinct CC0, CC2, combined, last A-equivalent, first B-equivalent:', tag, *stats, file=sys.stderr)
    selected = {r[0] for r in points} | {1000,15000,3300,3800,4300,5600}
    for a,b in zip(rows,rows[1:]):
        if a[4] != b[4] and (a[4]==0 or b[4]==256):
            selected.update([a[0],b[0]])
    cases = 0
    for k,x,y,w,mix in rows:
        if k not in selected:
            continue
        for tag in (37,10):
            outputs = [p.replay(path,x,y,w,tag) for path in ('MON','indirect','REC2','REC6')]
            assert outputs[0] == outputs[1] == outputs[2]
            if k == 3200:
                assert outputs[0] != outputs[3]
            if k == 5600:
                assert outputs[0] == outputs[3]
            cases += 4
        print(k,x,y,w,mix,file=sys.stderr)
    print(f'PASS: {cases} segmented R2Y runs, {len(selected)} temperatures, two styles, four paths', file=sys.stderr)
    if csv_output:
        writer = csv.writer(sys.stdout, lineterminator='\n')
        writer.writerow(['K','awb_0','awb_1','raw_weight','B_parts_of_256'])
        writer.writerows(rows)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    parser = argparse.ArgumentParser()
    parser.add_argument('--csv', action='store_true')
    run(parser.parse_args().csv)

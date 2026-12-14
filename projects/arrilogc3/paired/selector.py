"""Local-only S1M2E parameter tests. CPU emulation stops before hardware output."""
import struct
import numpy as np
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm64_const import (UC_ARM64_REG_PC as PC, UC_ARM64_REG_SP as SP,
    UC_ARM64_REG_X0 as X0, UC_ARM64_REG_X1 as X1, UC_ARM64_REG_X2 as X2,
    UC_ARM64_REG_X20 as X20, UC_ARM64_REG_X21 as X21, UC_ARM64_REG_X28 as X28, UC_ARM64_REG_LR as LR)
from verify import image

BASE = 0x11d3d6000
PARAM = 0x10f910000
IN, STYLE, CTX, OUT, STACK, END = (0x3000000 + n*0x10000 for n in range(6))
DIR = 'work/s1m2e_base/decrypted/S1M2E/'


class Pipeline:
    def __init__(self):
        self.app = image(DIR+'_views/app.bin', 'f740fec0febba3ae')
        self.eep = image(DIR+'18_eep_fix.bin', 'c82b02ae6d3f430a')
        self.vm = u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for base, data, prot in [(BASE, self.app, UC_PROT_READ | UC_PROT_EXEC),
                                 (PARAM, self.eep, UC_PROT_READ)]:
            u.mem_map(base, (len(data)+4095) & ~4095, prot)
            u.mem_write(base, data)
        u.mem_map(IN, 0x60000)
        for target in (0xb4c, 0x51c, 0x10f4, 0x13a4, 0xa47740, 0xa47760, 0x518970, 0x519200, 0xa5a190):
            u.hook_add(UC_HOOK_CODE, self.observe, begin=BASE+target, end=BASE+target)
        u.hook_add(UC_HOOK_MEM_WRITE, self.capture, begin=OUT, end=OUT+0x3000)

    def capture(self, u, kind, addr, size, val, user):
        for off in (0x70, 0x14c4, 0x20, 0x1672):
            if addr <= OUT+off < addr+size:
                self.writes.append((hex(u.reg_read(PC)-BASE),hex(off),size,val & ((1 << (8*size))-1)))

    def observe(self, u, pc, size, user):
        a,b,n = (u.reg_read(r) for r in (X0,X1,X2))
        k = pc-BASE
        if k==0x518970:
            self.gamma_type = a
            return
        if k==0x519200:
            self.descriptor = a
            return
        if k==0xa5a190:
            self.curves.append(b-BASE)
            return
        if k==0x10f4:
            u.reg_write(X0,bytes(u.mem_read(a,32)).index(b'\0'))
        elif k==0x13a4:
            assert n <= 32
            u.reg_write(X0,int(u.mem_read(a,n)!=u.mem_read(b,n)))
        elif k in (0xb4c,0x51c):
            assert 0 <= n <= 0x10000 and IN <= a <= STACK+0x10000-n
            u.mem_write(a, bytes(u.mem_read(b,n)) if k==0xb4c else bytes([b & 255])*n)
        else:
            assert a, f'assertion at {u.reg_read(LR)-BASE:#x} line {n}'
        u.reg_write(PC,u.reg_read(LR))

    def call(self, start, stop=None):
        u = self.vm
        dest = END if stop is None else BASE + stop
        u.reg_write(SP,STACK+0x8000)
        u.reg_write(LR,END)
        try:
            u.emu_start(BASE+start, dest, count=200000)
            assert u.reg_read(PC)==dest
        except Exception:
            print('at',hex(u.reg_read(PC)-BASE), 'caller',hex(u.reg_read(LR)-BASE))
            raise

    def parse_tag(self, text):
        """Run the last three comparisons of the LUT tag parser on a normalized token."""
        u = self.vm
        u.mem_write(STACK+0x80b0,struct.pack('32s',text.encode('ascii')))
        u.reg_write(X20,IN)
        self.call(0x8916cc,0x8911b4)
        return struct.unpack('<I', u.mem_read(IN+0x1c,4))[0]

    def run(self, tag, weight=256, *, override=False, bypass=False):
        u = self.vm
        self.curves, self.writes = [], []
        self.gamma_type = self.descriptor = None
        u.mem_write(IN,bytes(0x50000))
        if isinstance(tag, str):
            tag = self.parse_tag(tag)
        # Explicit bridge between the parser result and the selector request.
        u.mem_write(IN+4,bytes([tag]))
        u.reg_write(X0,IN)
        u.reg_write(X1,IN+0x2000)
        u.reg_write(X2,STYLE)
        self.call(0x51a730)
        assert len(self.curves)==4 and len(set(self.curves))==1
        k = self.curves[0]
        assert u.mem_read(STYLE+0x38,200)==self.app[k+8:k+208]
        u.reg_write(X21,STYLE)
        u.reg_write(X28,CTX)
        self.call(0xa50b30,0xa50b40)
        u.mem_write(CTX+0x258,struct.pack('<H',weight))
        if override:
            u.mem_write(CTX+0xb20,struct.pack('<Q',IN+0x1000))
            u.mem_write(IN+0x1018,struct.pack('<IIQ',0x9999,0,IN+0x2000))
        if bypass:
            u.mem_write(CTX+0xab4,struct.pack('<I',7))
        u.reg_write(X0,CTX)
        u.reg_write(X1,IN+0x4000)
        u.reg_write(X2,OUT)
        self.call(0x8b4e70)
        def read(fmt, addr):
            return struct.unpack('<'+fmt,u.mem_read(addr,struct.calcsize('<'+fmt)))
        style = read('B',CTX+0x1ce)[0]
        assert style == read('I',STYLE+0xae8)[0]
        assert self.descriptor == read('I',STYLE+8)[0]
        assert read('B',CTX+0x2c)[0] == 0x16
        assert any(w[1]=='0x14c4' for w in self.writes)
        return dict(tag=tag, style=style, gamma=self.gamma_type, desc=self.descriptor,
                    curves=[hex(k) for k in sorted(set(self.curves))],
                    tdl=[hex(p-BASE if p>=BASE else p) for p in read('3Q',OUT+0x70)],
                    enabled=read('B',OUT+0x108)[0], block=read('I',OUT+0x110)[0],
                    black=read('I',OUT+0x14c4)[0], cc0=read('9h',OUT+0x20),
                    bias=read('3h',OUT+0x18), cc2=read('9h',OUT+0x1672))


def mixed_coefficients(app, style, weight):
    record = 0x1e8e460+style*0x424
    w = min(256, max(0, weight-256))
    def mix(offset, n):
        a,b = np.frombuffer(app, '<i2', 2*n, record+offset).astype(np.int64).reshape(2,n)
        return tuple(((256-w)*a+w*b+128)//256)
    return mix(2,9), mix(0x26,3), mix(0x400,9)


def audit():
    p = Pipeline()
    assert [p.parse_tag(s) for s in ('VLOG','LOGC3','LOGC','XYZ')]==[10,37,37,49]
    cases = {37:(16,27,101,89,95,0x2161480,9),10:(15,19,65,130,128,0x21b7a60,8),
             11:(7,7,26,119,128,0x21b7a60,8)}
    for tag,(style,typ,desc,record,black,first,num) in cases.items():
        result = p.run({10:'VLOG',37:'LOGC3'}.get(tag,tag))
        print(result, p.writes)
        assert result['tag']==tag
        for w in range(256,513):
            r = p.run(tag,w)
            assert (r['style'],r['gamma'],r['desc'],r['black'])==(style,typ,desc,black)
            assert r['curves']==[hex(0x1e87370+208*record)]
            assert r['enabled']==1 and r['block']==65536+num
            assert r['tdl']==[hex(first+0x4cc4*i) for i in range(3)]
            assert (r['cc0'],r['bias'],r['cc2'])==mixed_coefficients(p.app,style,w)
            assert [a[3] for a in p.writes if a[1]=='0x14c4']==[black]
        r=p.run(tag,override=True)
        assert r['tdl']==[hex(IN+0x2000+0x4cc4*i) for i in range(3)]
        assert r['block']==0x9999 and r['black']==black and r['enabled']==1
        r=p.run(tag,bypass=True)
        assert r['black']==black and r['enabled']==0 and r['tdl']==['0x0']*3
        assert p.run(tag)==result
    print('PASS: 4 parser tokens, 771 weight cases, 6 table controls, 3 repeat checks')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    audit()

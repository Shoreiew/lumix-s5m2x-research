"""Run S1M2E imaging request slices. No camera, external I/O or firmware edits."""
import csv
import sys
from collections import Counter
from itertools import product

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm64_const import (UC_ARM64_REG_X3 as X3, UC_ARM64_REG_X4 as X4,
                               UC_ARM64_REG_X20 as X20, UC_ARM64_REG_X21 as X21)
from weight610 import (Audit, BASE, CTX, IN, STYLE, REC, FRAME, LR, PC, X0, X1, X2,
                       X19, X28, WEIGHT, put, read)
from selector import mixed_coefficients

STATE = 0x117D887F8
SLOTS = 0x11210DA00
STRIDE = 0x9C00
SERIAL = 0x117CE24B4
REQUEST = IN+0x1000
OUTPUT = 0x6B98
SKIP = {0x892C60, 0x8875F0, 0x88F860, 0x884800, 0x8B9880, 0x88BC00, 0x8B8670}
INVALID = {3, 6, 7, 9, 12, 17, 28, 30}


class Dispatch(Audit):
    def __init__(self):
        super().__init__()
        u = self.vm
        for addr, length in [(STATE,0x3000), (SLOTS,265*STRIDE), (SERIAL,4),
                             (0x117AB6000,4096), (0x1109CF6E8,0x7000)]:
            for page in range(addr & ~4095, addr+length, 4096):
                if not any(lo<=page<=hi for lo,hi,_ in u.mem_regions()):
                    u.mem_map(page,4096)
        for off,addr in [(0x94E8F0,STATE), (0x483768,STATE), (0xA4F420,STATE),
                         (0x88DF88,SLOTS), (0x88DF98,SERIAL), (0x88DFA0,SLOTS+264*STRIDE+OUTPUT)]:
            assert read(u,BASE+off,'Q') == (addr,), hex(off)
        self.calls = []
        for off in SKIP | {0x8B4E70}:
            u.hook_add(UC_HOOK_CODE,self.stage,begin=BASE+off,end=BASE+off)
        self.watch = None
        u.hook_add(UC_HOOK_MEM_WRITE,self.write_slot,begin=SLOTS,end=SLOTS+265*STRIDE-1)
        u.hook_add(UC_HOOK_MEM_READ,self.read_state,begin=STATE+0x2F15,end=STATE+0x2F15)
        self.state_reads = []

    def observe(self,u,pc,size,user):
        # Extend the 609 memcpy/memset destination check to mapped image slots.
        if pc-BASE in (0xB4C,0x51C):
            a,b,n = (u.reg_read(r) for r in (X0,X1,X2))
            if SLOTS<=a<SLOTS+265*STRIDE:
                assert 0<n<=STRIDE and (a-SLOTS)%STRIDE+n<=STRIDE
                if pc-BASE==0x51C and n==STRIDE:
                    assert a==self.watch and b==0
                    self.clears += 1
                data = bytes(u.mem_read(b,n)) if pc-BASE==0xB4C else bytes([b&255])*n
                u.mem_write(a,data)
                u.reg_write(PC,u.reg_read(LR))
                return
        super().observe(u,pc,size,user)

    def read_state(self,u,kind,addr,size,value,user):
        self.state_reads.append((u.reg_read(PC)-BASE,read(u,addr,'B')[0]))

    def stage(self,u,pc,size,user):
        if self.watch is None:
            return
        if pc-BASE in SKIP:
            u.reg_write(PC,u.reg_read(LR))
            return
        self.calls.append(tuple(u.reg_read(r) for r in (X0,X1,X2)))

    def write_slot(self,u,kind,addr,size,value,user):
        if self.watch is None:
            return
        off = addr-self.watch-OUTPUT
        if off in (0,4,0x14C4):
            self.stores.append((u.reg_read(PC)-BASE,off,value))

    def request(self,active,mode,flag,special):
        u = self.vm
        self.state_reads = []
        for off,val in [(0x2F0F,active),(0x2F01,mode),(0x2F15,flag<<4)]:
            put(u,STATE+off,val,'B')
        put(u,IN+0x24,0x20502 if special else 0,'I')
        put(u,REQUEST+0x458,0xFFFF,'I')
        u.reg_write(X19,REQUEST)
        u.reg_write(X20,IN)
        u.reg_write(X21,BASE+0x94E000)
        self.call(0x94E4B0,0x94E4E8)
        req = read(u,REQUEST+0x458,'I')[0]
        expected = 5 if special else 2
        if active and mode==0x36:
            expected = 0
        if active and mode in (9,0x6F) and not flag:
            expected = 6
        assert req==expected, (active,mode,flag,special,req)
        return req

    def message(self,outer):
        u = self.vm
        for reg,val in ((X0,REQUEST),(X1,IN+0x2000),(X2,IN+0x3000)):
            u.reg_write(reg,val)
        self.call(0x4F44A0 if outer else 0x4F4340,0x1A7C)
        assert u.reg_read(X0)==81
        msg = u.reg_read(X1)
        assert read(u,msg+8,'I')==(outer,)
        payload = read(u,msg+0x10,'Q')[0]
        args = read(u,payload,'QQQ')
        assert args == (REQUEST,IN+0x2000,IN+0x3000)
        u.reg_write(X0,msg)
        self.call(0x3E6BD0,0x3E42C0 if outer else 0x3E3D00)
        assert read(u,u.reg_read(X0),'QQQ')==args
        return msg

    def receive(self,req,mode):
        u = self.vm
        self.events = []
        put(u,REQUEST,8,'I')
        u.reg_write(X0,REQUEST)
        u.reg_write(X1,STYLE)
        u.reg_write(X2,REC)
        target = {0:0x47D230, 2:0x47D550, 5:0x4830B0,
                  6:0x472490 if mode==0x6F else 0x4721F0}[req]
        self.call(0x483510,target)
        assert self.events==[(0x4835E4,512)]
        if req==6:
            assert self.state_reads==[(0x94E4C4,0),(0x48363C,0)]
            assert u.reg_read(X0)==REC+0x18
        return target

    def mask(self,key,w1=0,w2=0,w4=0,flags=0):
        u = self.vm
        for bit,off in enumerate((0x910,0x9D8,0x9D9)):
            put(u,STATE+off,(flags>>bit)&1,'B')
        for reg,val in zip((X0,X1,X2,X3,X4),(key,w1,w2,22,w4)):
            u.reg_write(reg,val)
        self.call(0xA4EFD0,0xA4EFE0 if key in INVALID else None)
        return None if key in INVALID else u.reg_read(X0)

    def slot(self,kind,index,key,clear,weight,tag):
        u = self.vm
        # Use the selector and AWB branches verified by 610 for the baseline.
        x,y,w = self.kelvin(weight)
        self.replay('MON',x,y,w,tag)
        assert read(u,WEIGHT)==(w,)
        put(u,CTX,kind,'B')
        put(u,CTX+0xAF0,index,'I')
        put(u,CTX+0xAF8,clear,'B')
        put(u,FRAME+0x78,key,'I')
        put(u,FRAME+0x8C,0,'I')
        u.reg_write(X2,0)
        u.reg_write(X21,STYLE)
        u.reg_write(X28,CTX)
        self.call(0xA50F40,0xA50F5C)
        mask = read(u,CTX+0xAF4,'I')[0]
        assert mask==self.mask(key,w4=read(u,STYLE+0xAF8,'B')[0])
        base = SLOTS+index*STRIDE
        out = base+OUTPUT
        u.mem_write(base,bytes(STRIDE))
        put(u,out,1,'B')
        put(u,out+4,41,'I')
        put(u,out+0x14C4,777,'I')
        put(u,SERIAL,41,'I')
        self.calls,self.stores,self.events,self.clears = [],[],[],0
        self.watch = base
        u.reg_write(X0,CTX)
        self.call(0x88D990)
        self.watch = None
        assert read(u,SERIAL,'I')==(42,) and self.clears==clear
        got = (read(u,out,'B')[0],read(u,out+4,'I')[0],read(u,out+0x14C4,'I')[0])
        if mask & (1<<22):
            assert self.calls==[(CTX,SLOTS+264*STRIDE+OUTPUT,out)]
            assert self.events==[(0x8B4EF8,w)]
            black = 95 if tag==37 else 128
            assert got==(1,42,black) and self.stores[:2]==[(0x88DC38,0,1),(0x88DC48,4,42)]
            assert len(self.stores)==3 and self.stores[2][2]==black
            assert read(u,out+0x110,'I')==(65545 if tag==37 else 65544,)
            actual = read(u,out+0x20,'9h'),read(u,out+0x18,'3h'),read(u,out+0x1672,'9h')
            assert actual==mixed_coefficients(self.app,16 if tag==37 else 15,w)
        else:
            assert not self.stores and not self.events and not self.calls
            assert got==((0,0,0) if clear else (1,41,777))
        return mask,got

def main():
    p = Dispatch()
    out = csv.writer(sys.stdout,lineterminator='\n')
    out.writerow(['key','mask_default','mask_variants','bit22','status'])
    for outer in (0,1):
        ring = [p.message(outer) for _ in range(9)]
        assert len(set(ring[:8]))==8 and ring[0]==ring[8]
    counts = Counter()
    for args in product(range(2),range(256),range(2),range(2)):
        req = p.request(*args)
        counts[req,p.receive(req,args[1])] += 1
    print('Queue 81: both 8-slot rings passed. Requests:',counts,file=sys.stderr)
    enabled = set()
    for key in range(37):
        variants = [p.mask(key,*a) for a in product(range(2),range(2),range(2),range(8))]
        if key in INVALID:
            assert set(variants)=={None}
            out.writerow([key,'','','','assertion_path'])
            continue
        bits = {v>>22 & 1 for v in variants}
        assert len(bits)==1
        bit = bits.pop()
        if bit:
            enabled.add(key)
        out.writerow([key,hex(variants[0]),len(set(variants)),bit,'ok'])
    print('Keys with bit 22:',sorted(enabled),file=sys.stderr)
    for key in sorted(set(range(37))-INVALID):
        for clear in (0,1):
            p.slot(1,8,key,clear,4000,37)
    for index,tag,k in product((0,7,8,261),(10,37),(3200,4000,5600)):
        p.slot(int(index>=8),index,0 if index<8 else 4,1,k,tag)
    print('PASS: 58 REC-slot controls and 24 boundary-slot samples',file=sys.stderr)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()

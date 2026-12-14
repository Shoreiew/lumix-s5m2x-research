"""Cross-check the two V-Log builders. Evaluate a conditional TDL-to-CC2 model."""
import struct
import csv
import sys
import numpy as np
from selector import (Pipeline, IN, OUT, CTX, STACK, END, LR, SP, X0, X1, X2, PC,
                      Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, image)
from verify import forward, tables

S5 = 0x11ca36000


class S5Builder:
    def __init__(self):
        self.vm = u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        app = image('work/compress_pr_app.bin','75a4946f2b762f0b')
        eep = image('analysis/comps/18_eep_fix.bin','43a58802a3a37536')
        for addr,data in [(S5,app),(0x10f870000,eep)]:
            u.mem_map(addr,(len(data)+4095)&-4096,5)
            u.mem_write(addr,data)
        u.mem_map(IN,0x60000)
        u.hook_add(UC_HOOK_CODE,self.copy,begin=S5+0x10a4,end=S5+0x10a4)

    @staticmethod
    def copy(u,pc,size,user):
        a,b,n = (u.reg_read(r) for r in (X0,X1,X2))
        assert IN<=a<=STACK-n and 0<=n<=65536
        u.mem_write(a,bytes(u.mem_read(b,n)))
        u.reg_write(PC,u.reg_read(LR))

    def run(self, style, weight):
        u = self.vm
        u.mem_write(IN,bytes(0x50000))
        u.mem_write(CTX+0x1ce,bytes([style]))
        u.mem_write(CTX+0x2c,b'\x16')
        u.mem_write(CTX+0x224,struct.pack('<H',weight))
        for r,j in [(X0,CTX),(X1,OUT),(X2,IN),(SP,STACK+0x8000),(LR,END)]:
            u.reg_write(r,j)
        u.emu_start(S5+0x823df0,S5+0x824970,count=100000)
        assert u.reg_read(PC)==S5+0x824970
        def read(addr,fmt):
            return struct.unpack('<'+fmt,u.mem_read(addr,struct.calcsize('<'+fmt)))
        assert read(IN+0x68,'3Q') == tuple(S5+0x1f30520+i*0x4cc4 for i in range(3))
        return dict(cc0=read(IN+0x18,'9h'),bias=read(IN+0x10,'3h'),cc2=read(OUT+0x1592,'9h'),
                    black=read(OUT+0x13e4,'I')[0],tdl_params=read(OUT+0x28,'8B'))


def compare(s5, e):
    for tag in (10,11):
        for weight in range(256,513):
            r=e.run(tag,weight)
            s=s5.run(r['style'],weight)
            r['tdl_params']=tuple(e.vm.mem_read(OUT+0x108,8))
            for key in s:
                assert s[key]==r[key],(tag,weight,key,s[key],r[key])
    print('S5 vs S1M2E V-Log PASS, 514 cases')


def curve(e, r):
    k=int(r['curves'][0],16)
    return np.frombuffer(e.app,'<u2',98,k+12).astype(np.int64).reshape(2,49)


def gamma14(knots, x, black, rounding):
    """Exact rational interpolation under one of two hypothesized roundings."""
    xx, yy=knots
    x=np.asarray(x)
    if not np.issubdtype(x.dtype,np.integer) or np.any((x<0)|(x>16383)):
        raise ValueError('Expected 14-bit integers')
    i=np.minimum(np.searchsorted(xx,x,side='right')-1,47)
    d=xx[i+1]-xx[i]
    n=(x-xx[i])*(yy[i+1]-yy[i])
    return yy[i]+(n+(d//2 if rounding else 0))//d+black


def ambiguity(e, writer=None):
    x=np.arange(16384)
    if writer:
        writer.writerow(['rounding','vlog10','x14_first','x14_last','logc3_min','logc3_max','minimax10','worst_error'])
    for rounding in (True,False):
        v,a=[gamma14(curve(e,r),x,r['black'],rounding) for r in (e.run(10),e.run(37))]
        assert (v[0],v[-1],a[0],a[-1])==(128,899,95,877)
        _,first,count=np.unique(v,return_index=True,return_counts=True)
        lo,hi=a[first],a[first+count-1]
        center=(lo+hi)//2
        pred=np.repeat(center,count)
        assert np.all(np.diff(v)>=0) and np.all(np.diff(a)>=0)
        assert np.max(abs(a-pred))==1
        if writer:
            for j,k in enumerate(first):
                writer.writerow(['nearest' if rounding else 'floor',v[k],k,k+count[j]-1,
                                 lo[j],hi[j],center[j],hi[j]-center[j]])
        print('gray', 'nearest' if rounding else 'floor', 'span hist',np.bincount(hi-lo),
              'unique inputs',count[lo==hi].sum(),'best worst error',np.max(abs(a-pred)),
              'example 610',np.flatnonzero(v==610)[[0,-1]],np.unique(a[v==610]))


def model(grid, knots, r, coords, with_cc2=True):
    """TDL grid units in, predicted codes out. Assumes identity intermediate stages.

    This intentionally excludes CC0, which acts BEFORE the supplied coordinates.
    """
    linear=np.clip(np.floor(forward(grid,coords)/128+0.5),0,16383).astype(np.int64)
    y=gamma14(knots,linear,r['black'],True)
    if with_cc2:
        y=(y@np.array(r['cc2']).reshape(3,3).T+256)//512
    return np.clip(y,0,1023)


def trial(e):
    grid_v,grid_a=tables()
    pair=np.array([[16,0,15],[16,0,16]])
    for tag, grid in [(10,grid_v),(37,grid_a)]:
        for w in (256,384,512):
            r=e.run(tag,w)
            assert r['tdl']==[hex((0x21b7a60 if tag==10 else 0x2161480)+0x4cc4*i) for i in range(3)]
            knots=curve(e,r)
            assert np.array_equal(gamma14(knots,knots[0],0,True),knots[1])
            z=model(grid,knots,r,pair)
            assert np.array_equal(z[0],z[1]) == (tag==10)
            print('model',tag,w,'collision pair',z.tolist(), 'neutral high',
                  model(grid,knots,r,[[16]*3])[0].tolist())
    axes=np.arange(1024,8193,512)
    a=np.stack(np.meshgrid(axes,axes,axes,indexing='ij'),-1).reshape(-1,3)
    points=np.vstack((a,a+[1,0,0]))/1024
    for weight,expected in [(256,259),(384,259),(512,258)]:
        r,s=e.run(10,weight),e.run(37,weight)
        v,v2=np.split(model(grid_v,curve(e,r),r,points),2)
        t,t2=np.split(model(grid_a,curve(e,s),s,points),2)
        mask=(v.min(1)>128)&(v.max(1)<899)&(t.min(1)>95)&(t.max(1)<877)
        mask &= (v==v2).all(1)&(t!=t2).any(1)&(np.ptp(v,axis=1)>30)
        assert mask.sum()==expected
        i=np.flatnonzero(mask)[0]
        print('adjacent',weight,mask.sum(),a[i],v[i],t[i],t2[i])


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    e=Pipeline()
    if sys.argv[1:]==['--gray-csv']:
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):
            ambiguity(e,csv.writer(sys.__stdout__,lineterminator='\n'))
    else:
        compare(S5Builder(),e)
        ambiguity(e)
        trial(e)

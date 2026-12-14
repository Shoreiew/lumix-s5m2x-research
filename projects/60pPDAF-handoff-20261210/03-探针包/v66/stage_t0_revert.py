#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_t0_revert.py -- 2 desc/8B：T0[0] 10->5, T0[7] 10->5（恢复显示/录制链路）"""
import sys,time,struct
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
T0_0=0x4_1EAD4810; T0_7=0x4_1EAD482C; NEW5=struct.pack("<I",5)
c=el3warm.Cam(cap48=300); c.pace=0.03
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    while a<(pa+n+3)&~3: buf+=c.read48(a); a+=4
    return bytes(buf[pa-start:(pa-start)+n])
l0=rd(T0_0,4); l7=rd(T0_7,4); print("T0[0]:",l0.hex()," T0[7]:",l7.hex())
NEW=NEW5+NEW5; EXP=l0+l7
desc=struct.pack("<QII",T0_0,4,0)+struct.pack("<QII",T0_7,4,4)
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,2); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A004000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.2)
ok=(rd(el3warm.NEWBUF,8)==NEW and rd(el3warm.EXPBUF,8)==EXP and rd(el3warm.DESC,len(desc))==desc)
print("回读:", "OK" if ok else "FAIL")
if not ok: c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> ARMED"%hex(c.read32(el3warm.MB_REQ)))
c.close()

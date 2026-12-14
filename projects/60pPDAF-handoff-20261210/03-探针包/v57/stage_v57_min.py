#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v57_min.py -- 最小读版：只读 2 个 hook 现场；cave 区 EXP 按已确认的 stock 零处理。"""
import sys,time,struct
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v57")
cd=(V/"cave_d.bin").read_bytes(); ce=(V/"cave_e.bin").read_bytes()
HOOKD=bytes.fromhex("acd8ca17"); HOOKE=bytes.fromhex("cb1acb17")
D_PA=0x4_1CA37F80; D_LEN=len(cd)
HD_PA=0x4_1D781CD0
E_PA=0x4_1CA38040; E_LEN=len(ce)
HE_PA=0x4_1D771514
c=el3warm.Cam(cap48=500); c.pace=0.02
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    while a<(pa+n+3)&~3: buf+=c.read48(a); a+=4
    return bytes(buf[pa-start:(pa-start)+n])
xd=rd(HD_PA,4); xe=rd(HE_PA,4)
print("live hookD=%s hookE=%s"%(xd.hex(),xe.hex()))
if xd not in (bytes.fromhex("014084d2"),HOOKD): print("!! hookD 异常"); sys.exit(1)
if xe not in (bytes.fromhex("e00317aa"),HOOKE): print("!! hookE 异常"); sys.exit(1)
NEW=cd+HOOKD+ce+HOOKE
EXP=bytes(len(cd))+xd+bytes(len(ce))+xe
descs=[(D_PA,D_LEN,0),(HD_PA,4,D_LEN),(E_PA,E_LEN,D_LEN+4),(HE_PA,4,D_LEN+4+E_LEN)]
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("4 desc NEW=%dB"%len(NEW))
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,4); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A001000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.2)
gd=rd(el3warm.DESC,len(desc))
print("DESC回读:", "OK" if gd==desc else "FAIL")
if gd!=desc: c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> %s"%(hex(c.read32(el3warm.MB_REQ)),"ARMED" if c.read32(el3warm.MB_REQ)==el3warm.MAGIC else "FAIL"))
c.close()

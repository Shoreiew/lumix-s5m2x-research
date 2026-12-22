#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_t0_7.py -- 1 desc/4B：T0[7] 5 -> 10（PA 0x4_1EAD482C）
让 60p 视频 drive 链（drive index 7）拿到 SDM10（含 +0x8E=1/+0xA2=8/+0xB0=0xD）。"""
import sys,time,struct
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
T0_7=0x4_1EAD482C; OLD=struct.pack("<I",5); NEW=struct.pack("<I",10)
c=el3warm.Cam(cap48=300); c.pace=0.03
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    while a<(pa+n+3)&~3: buf+=c.read48(a); a+=4
    return bytes(buf[pa-start:(pa-start)+n])
live=rd(T0_7,4); print("T0[7] live:",live.hex())
if live==OLD: print("将写入 T0[7]=10")
elif live==NEW: print("T0[7] 已=10（将 skip）")
else: print("!! T0[7] 异常，停止"); sys.exit(1)
desc=struct.pack("<QII",T0_7,4,0)
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,1); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A002000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,live)
time.sleep(0.2)
ok=(rd(el3warm.NEWBUF,4)==NEW and rd(el3warm.EXPBUF,4)==live and rd(el3warm.DESC,len(desc))==desc)
print("回读:", "OK" if ok else "FAIL")
if not ok: c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> ARMED"%hex(c.read32(el3warm.MB_REQ)))
c.close()

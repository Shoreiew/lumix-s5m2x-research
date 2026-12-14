#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_e1_only.py -- 1 desc/4B：E1（file 0x89F834 stock 60260034 -> 1f2003d5 NOP）
用于恢复 fill 路径必要条件（E1 + 完整 h1v3）。"""
import sys,time,struct
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
E1=0x4_1D2D5834; OLD=bytes.fromhex("60260034"); NEW=bytes.fromhex("1f2003d5")
c=el3warm.Cam(cap48=300); c.pace=0.03
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    while a<(pa+n+3)&~3: buf+=c.read48(a); a+=4
    return bytes(buf[pa-start:(pa-start)+n])
live=rd(E1,4); print("E1 live:",live.hex())
if live==OLD: print("将写入 E1")
elif live==NEW: print("E1 已应用（将 skip）")
else: print("!! E1 异常，停止"); sys.exit(1)
desc=struct.pack("<QII",E1,4,0)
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

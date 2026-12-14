#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v66_fix.py -- 3 desc：恢复 G2 hook(0x89C438)为 stock + 安装 v6.6 cave/hook。
EXP=live（cave 区被 v6.5 cave 部分占用，必须读现场）。"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v66"); meta=json.loads((V/"build_v66.json").read_text())
cave=(V/"cave_v66.bin").read_bytes()
CAVE_PA=int(meta["cave"]["pa"],0); HOOK_PA=int(meta["site"]["pa"],0); HOOK_NEW=bytes.fromhex(meta["site"]["new_le"])
G2_PA=0x4_1D2D2438; G2_STOCK=bytes.fromhex("06fbff97"); G2_OLD=bytes.fromhex("3297dd17")
c=el3warm.Cam(cap48=600); c.pace=0.03
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start; need=(pa+n+3)&~3
    while a<need:
        for t in range(6):
            try: buf+=c.read48(a); a+=4; break
            except Exception:
                if t==5: raise
                time.sleep(1.2)
    return bytes(buf[pa-start:(pa-start)+n])
g2=rd(G2_PA,4); hk=rd(HOOK_PA,4); ca=rd(CAVE_PA,len(cave))
print("live G2:",g2.hex()," hook:",hk.hex()," cave首8:",ca[:8].hex())
if g2 not in (G2_STOCK,G2_OLD): print("!! G2 状态异常"); sys.exit(1)
if hk not in (bytes.fromhex(meta["site"]["stock_le"]),HOOK_NEW): print("!! hook 状态异常"); sys.exit(1)
NEW=G2_STOCK+cave+HOOK_NEW; EXP=g2+ca+hk
descs=[(G2_PA,4,0),(CAVE_PA,len(cave),4),(HOOK_PA,4,4+len(cave))]
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("3 desc NEW=%dB"%len(NEW))
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,3); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A002000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.2)
gd=rd(el3warm.DESC,len(desc)); print("DESC回读:", "OK" if gd==desc else "FAIL")
if gd!=desc: c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> ARMED"%hex(c.read32(el3warm.MB_REQ)))
c.close()

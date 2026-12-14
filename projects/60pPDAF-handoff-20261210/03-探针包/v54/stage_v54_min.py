#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v54_min.py -- 3 desc/204B：E1 + cave + hook（洞已确认为 0，跳过清洞）
前置：完整 h1v3 已在 DRAM（SDM10==payload 含 +0x8E=1；map/TG/VdOut/T0==payload）。"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v54"); meta=json.loads((V/"build_v54.json").read_text())
cave=(V/"cave_v54.bin").read_bytes(); hook=bytes.fromhex(meta["hook"]["new_le"]); e1=bytes.fromhex(meta["e1"]["new_le"])
E1_PA=0x4_1D2D5834; CAVE_PA=0x4_1CA37DC0; HOOK_PA=0x4_1D301110
c=el3warm.Cam(cap48=1000); c.pace=0.02
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start; need=(pa+n+3)&~3
    while a<need:
        for t in range(6):
            try: buf+=c.read48(a); a+=4; break
            except Exception:
                if t==5: raise
                time.sleep(0.8)
    return bytes(buf[pa-start:(pa-start)+n])
e1l=rd(E1_PA,4); ca=rd(CAVE_PA,len(cave)); hk=rd(HOOK_PA,4)
print("live E1=%s hook=%s cave首8=%s"%(e1l.hex(),hk.hex(),ca[:8].hex()))
if e1l not in (bytes.fromhex("60260034"),e1): print("!! E1 异常"); sys.exit(1)
if hk not in (bytes.fromhex("f353bea9"),hook): print("!! hook 异常"); sys.exit(1)
NEW=e1+cave+hook; EXP=e1l+ca+hk
descs=[(E1_PA,4,0),(CAVE_PA,len(cave),4),(HOOK_PA,4,4+len(cave))]
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("3 desc NEW=%dB"%len(NEW))
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,3); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A001000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.2)
gn=rd(el3warm.NEWBUF,len(NEW)); ge=rd(el3warm.EXPBUF,len(EXP)); gd=rd(el3warm.DESC,len(desc))
print("回读 NEW:%s EXP:%s DESC:%s"%("OK" if gn==NEW else "FAIL","OK" if ge==EXP else "FAIL","OK" if gd==desc else "FAIL"))
if not(gn==NEW and ge==EXP and gd==desc): c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> %s"%(hex(c.read32(el3warm.MB_REQ)),"ARMED" if c.read32(el3warm.MB_REQ)==el3warm.MAGIC else "FAIL"))
c.close()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v54_full.py -- 8 desc/449B：h1v3 五段 + E1 + cave + hook
在录制开始 SMC 一次性写入，使录制时 h1v3（含 +0x8E=1）与 E1 同时生效。"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v54"); M7=Path("work/mode7")
meta=json.loads((V/"build_v54.json").read_text())
cave=(V/"cave_v54.bin").read_bytes(); hook=bytes.fromhex(meta["hook"]["new_le"]); e1=bytes.fromhex(meta["e1"]["new_le"])
payload=(M7/"m7_payload.bin").read_bytes(); expect=(M7/"m7_expect.bin").read_bytes()
SEG=[(0x4_1EAF9F60,192,0),(0x4_1EAF0DD2,1,192),(0x4_1EAF3B4C,4,193),(0x4_1EAF1438,44,197),(0x4_1EAD48C8,4,241)]
E1_PA=0x4_1D2D5834; CAVE_PA=0x4_1CA37DC0; HOOK_PA=0x4_1D301110
c=el3warm.Cam(cap48=2000); c.pace=0.02
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start; need=(pa+n+3)&~3
    while a<need:
        for t in range(8):
            try: buf+=c.read48(a); a+=4; break
            except Exception:
                if t==7: raise
                time.sleep(1.0)
    return bytes(buf[pa-start:(pa-start)+n])
NEW=b""; EXP=b""; descs=[]
for base,ln,off in SEG:
    ca=rd(base,ln)
    exp=expect[off:off+ln]
    print("段 %#x live==stock:%s"%(base,ca==exp))
    descs.append((base,ln,len(NEW))); NEW+=payload[off:off+ln]; EXP+=ca
e1l=rd(E1_PA,4); ca=rd(CAVE_PA,len(cave)); hk=rd(HOOK_PA,4)
print("E1=%s hook=%s cave首8=%s"%(e1l.hex(),hk.hex(),ca[:8].hex()))
if e1l not in (bytes.fromhex("60260034"),e1): print("!! E1 异常"); sys.exit(1)
if hk not in (bytes.fromhex("f353bea9"),hook): print("!! hook 异常"); sys.exit(1)
descs.append((E1_PA,4,len(NEW))); NEW+=e1; EXP+=e1l
descs.append((CAVE_PA,len(cave),len(NEW))); NEW+=cave; EXP+=ca
descs.append((HOOK_PA,4,len(NEW))); NEW+=hook; EXP+=hk
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("8 desc NEW=%dB"%len(NEW))
assert len(descs)==8 and len(NEW)<=0x400
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,8); c.write32(el3warm.MB_FLAGS,1)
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

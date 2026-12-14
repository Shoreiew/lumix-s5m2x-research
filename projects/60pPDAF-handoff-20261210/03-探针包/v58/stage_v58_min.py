#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v58_min.py -- 最小读版：cave 区 EXP=零（已确认 stock），只读 5 个 hook 现场。"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v58"); meta=json.loads((V/"build_v58.json").read_text())
cave=(V/"cave_merged.bin").read_bytes()
HOOK_STOCK={k:bytes.fromhex(meta["hooks"][k]["orig_le"]) for k in meta["hooks"]}
HOOK_NEW={k:bytes.fromhex(meta["hooks"][k]["new_le"]) for k in meta["hooks"]}
HOOK_PA={k:meta["hooks"][k]["site_pa"] for k in meta["hooks"]}
CAVE_PA=meta["cave_merged"]["pa"]
c=el3warm.Cam(cap48=500); c.pace=0.02
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    while a<(pa+n+3)&~3: buf+=c.read48(a); a+=4
    return bytes(buf[pa-start:(pa-start)+n])
live={}
for k in HOOK_PA:
    v=rd(HOOK_PA[k],4); live[k]=v
    print("hook_%s live=%s"%(k,v.hex()))
    if v not in (HOOK_STOCK[k],HOOK_NEW[k]): print("!! hook_%s 异常"%k); sys.exit(1)
NEW=cave+b"".join(HOOK_NEW[k] for k in HOOK_PA)
EXP=bytes(len(cave))+b"".join(live[k] for k in HOOK_PA)
descs=[(CAVE_PA,len(cave),0)]
off=len(cave)
for k in HOOK_PA:
    descs.append((HOOK_PA[k],4,off)); off+=4
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("%d desc NEW=%dB"%(len(descs),len(NEW)))
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,len(descs)); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A001000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.2)
gd=rd(el3warm.DESC,len(desc)); print("DESC回读:", "OK" if gd==desc else "FAIL")
if gd!=desc: c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> ARMED"%hex(c.read32(el3warm.MB_REQ)))
c.close()

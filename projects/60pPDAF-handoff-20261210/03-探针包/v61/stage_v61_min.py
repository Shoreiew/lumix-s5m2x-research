#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v61_min.py -- 最小读：cave 段 EXP=已知内容（v60 本包/全零），只读 6 个 hook 现场。"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v61"); meta=json.loads((V/"build_v61.json").read_text())
c60=(V/"cave_v60.bin").read_bytes(); cnew=(V/"cave_new.bin").read_bytes()
P60=int(meta["caves"]["v60"]["pa"],0); PNEW=int(meta["caves"]["new"]["pa"],0)
hooks={k:dict(pa=int(v["site_pa"],0), new=bytes.fromhex(v["new_le"]), old=bytes.fromhex(v["orig_le"])) for k,v in meta["hooks"].items()}
c=el3warm.Cam(cap48=300); c.pace=0.03
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    while a<(pa+n+3)&~3: buf+=c.read48(a); a+=4
    return bytes(buf[pa-start:(pa-start)+n])
live={}
for k,h in hooks.items():
    v=rd(h["pa"],4); live[k]=v
    if v not in (h["old"],h["new"]): print("!! hook %s 异常 %s"%(k,v.hex())); c.close(); sys.exit(1)
    print("hook %s %s %s"%(k,v.hex(),"已是本包" if v==h["new"] else "stock"))
NEW=c60+cnew+b"".join(hooks[k]["new"] for k in hooks)
EXP=c60+bytes(len(cnew))+b"".join(live[k] for k in hooks)
descs=[(P60,len(c60),0),(PNEW,len(cnew),len(c60))]
off=len(c60)+len(cnew)
for k in hooks:
    descs.append((hooks[k]["pa"],4,off)); off+=4
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("%d desc NEW=%dB"%(len(descs),len(NEW)))
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,len(descs)); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_1A000000); c.write64(el3warm.MB_DSTMAX1,0x4_1A002000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> ARMED"%hex(c.read32(el3warm.MB_REQ)))
c.close()

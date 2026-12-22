#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v54_custom.py -- 5 desc：①E2回滚 ②E1 ③cave ④hook ⑤清洞
当前假设：完整 h1v3（SDM10 payload 192B 含 +0x8E=1）+ map/TG/VdOut/T0 已在 DRAM。
"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
V=Path("work/s9port/probe/v54"); meta=json.loads((V/"build_v54.json").read_text())
cave=(V/"cave_v54.bin").read_bytes()
hook=bytes.fromhex(meta["hook"]["new_le"]); e1=bytes.fromhex(meta["e1"]["new_le"])
E2_PA=0x4_1D2D1FF0; E2_LIVE_EXP=bytes.fromhex("22008052"); E2_NEW=bytes.fromhex("22144038")
E1_PA=0x4_1D2D5834
CAVE_PA=0x4_1CA37DC0; HOOK_PA=0x4_1D301110
HOLE=0x4_1A000000; HOLEN=0x160
c=el3warm.Cam(cap48=4000); c.pace=0.025
def rd(pa,n):
    start=pa&~3; buf=bytearray(); a=start
    need=((pa+n+3)&~3)
    while a<need:
        for t in range(6):
            try:
                buf+=c.read48(a); a+=4; break
            except Exception:
                if t==5: raise
                time.sleep(1.0)
    return bytes(buf[pa-start:(pa-start)+n])
e2=rd(E2_PA,4); e1l=rd(E1_PA,4); ca=rd(CAVE_PA,len(cave)); hk=rd(HOOK_PA,4); hole=rd(HOLE+0x100,HOLEN)
print("live E2=%s E1=%s hook=%s cave首8=%s"%(e2.hex(),e1l.hex(),hk.hex(),ca[:8].hex()))
need_e2 = (e2==E2_LIVE_EXP)
if not need_e2 and e2!=E2_NEW:
    print("!! E2 live 异常(%s)，停止"%e2.hex()); sys.exit(1)
print("E2 状态:", "需回滚" if need_e2 else "已 stock，跳过")
if e1l not in (bytes.fromhex("60260034"),e1): print("!! E1 live 异常"); sys.exit(1)
if hk not in (bytes.fromhex("f353bea9"),hook): print("!! hook live 异常"); sys.exit(1)
NEW=b""; EXP=b""; descs=[]
if need_e2:
    descs.append((E2_PA,4,len(NEW))); NEW+=E2_NEW; EXP+=e2
descs.append((E1_PA,4,len(NEW))); NEW+=e1; EXP+=e1l
descs.append((CAVE_PA,len(cave),len(NEW))); NEW+=cave; EXP+=ca
descs.append((HOOK_PA,4,len(NEW))); NEW+=hook; EXP+=hk
descs.append((HOLE+0x100,HOLEN,len(NEW))); NEW+=bytes(HOLEN); EXP+=hole
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("5 desc NEW=%dB"%len(NEW))
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,len(descs)); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,HOLE); c.write64(el3warm.MB_DSTMAX1,HOLE+0x1000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,NEW); c.write_bytes(el3warm.EXPBUF,EXP)
time.sleep(0.3)
gn=rd(el3warm.NEWBUF,len(NEW)); ge=rd(el3warm.EXPBUF,len(EXP)); gd=rd(el3warm.DESC,len(desc))
print("回读 NEW:%s EXP:%s DESC:%s"%("OK" if gn==NEW else "FAIL","OK" if ge==EXP else "FAIL","OK" if gd==desc else "FAIL"))
if not(gn==NEW and ge==EXP and gd==desc): c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s -> %s"%(hex(c.read32(el3warm.MB_REQ)),"ARMED" if c.read32(el3warm.MB_REQ)==el3warm.MAGIC else "FAIL"))
c.close()

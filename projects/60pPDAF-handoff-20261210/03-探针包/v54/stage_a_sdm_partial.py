#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_a_sdm_partial.py -- 5 desc/237B：SDM10[+0x08,+0xC0) + map + TG + VdOut + T0
在录制 SMC 一次性写入 h1v3 数据（避开 SDM10 +0x04..0x07 运行期字段）。"""
import sys,time,struct,json
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
M7=Path("work/mode7"); payload=(M7/"m7_payload.bin").read_bytes(); expect=(M7/"m7_expect.bin").read_bytes()
SEG=[(0x4_1EAF9F68,0xB8,0x08),(0x4_1EAF0DD2,1,192),(0x4_1EAF3B4C,4,193),(0x4_1EAF1438,44,197),(0x4_1EAD48C8,4,241)]
c=el3warm.Cam(cap48=1500); c.pace=0.02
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
    live=rd(base,ln); exp=expect[off:off+ln]
    print("段 %#x len=%d live==stock:%s"%(base,ln,live==exp))
    descs.append((base,ln,len(NEW))); NEW+=payload[off:off+ln]; EXP+=live
desc=b"".join(struct.pack("<QII",pa,ln,o) for pa,ln,o in descs)
print("5 desc NEW=%dB"%len(NEW)); assert len(NEW)<=0x400
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,5); c.write32(el3warm.MB_FLAGS,1)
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

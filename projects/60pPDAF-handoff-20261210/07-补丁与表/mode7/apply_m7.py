#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_m7.py -- 经 EL3 写桩重放 h1v3 五件套（m7_payload/expect/desc）
单 Cam 长会话；先读 live 校验 == m7_expect；再 stage+ARM。"""
import sys,time,struct
sys.path.insert(0,'work/ctl'); sys.path.insert(0,'work/el3warm')
import el3warm
from pathlib import Path
HERE=Path("work/mode7")
payload=(HERE/"m7_payload.bin").read_bytes(); expect=(HERE/"m7_expect.bin").read_bytes(); desc=(HERE/"m7_desc.bin").read_bytes()
ndesc=len(desc)//16
print("payload=%dB expect=%dB ndesc=%d"%(len(payload),len(expect),ndesc))
c=el3warm.Cam(cap48=3000); c.pace=0.008
def rd(pa,n):
    """任意地址/长度读：按 4B 对齐窗口读后切片"""
    start=pa & ~3
    end=(pa+n+3) & ~3
    buf=bytearray()
    a=start
    while a<end:
        for t in range(4):
            try: buf+=c.read48(a); break
            except Exception: time.sleep(0.8)
        else: raise SystemExit("read timeout %#x"%a)
        a+=4
    off=pa-start
    return bytes(buf[off:off+n])
# 逐描述符读 live 并校验 == expect
live=b""
for i in range(ndesc):
    dst,ln,off=struct.unpack_from("<QII",desc,i*16)
    seg=rd(dst,ln); live+=seg
    exp_seg=expect[off:off+ln]
    ok = seg==exp_seg
    print(" desc%d dst=%#x len=%d src_off=%d live==stock: %s"%(i,dst,ln,off,ok))
    if not ok:
        print("   live  :",seg[:16].hex(),"expect:",exp_seg[:16].hex())
if live!=expect:
    print("!! live != m7_expect：当前不是 stock 状态，停止（先复盘）"); c.close(); sys.exit(1)
print("live==stock 校验通过")
# stage
c.write32(el3warm.MB_DONE,0); c.write32(el3warm.MB_STATUS,0)
c.write32(el3warm.MB_APPLIED,0); c.write32(el3warm.MB_SKIPPED,0)
c.write32(el3warm.MB_NDESC,ndesc); c.write32(el3warm.MB_FLAGS,1)
c.write64(el3warm.MB_DSTMIN,0x4_10000000); c.write64(el3warm.MB_DSTMAX,0x4_30000000)
c.write64(el3warm.MB_DSTMIN1,0x4_10000000); c.write64(el3warm.MB_DSTMAX1,0x4_30000000)
c.write_bytes(el3warm.DESC,desc); c.write_bytes(el3warm.NEWBUF,payload); c.write_bytes(el3warm.EXPBUF,expect)
time.sleep(0.3)
gn=rd(el3warm.NEWBUF,len(payload)); ge=rd(el3warm.EXPBUF,len(expect)); gd=rd(el3warm.DESC,len(desc))
print("回读 NEW:", "OK" if gn==payload else "FAIL", "EXP:", "OK" if ge==expect else "FAIL", "DESC:", "OK" if gd==desc else "FAIL")
if not(gn==payload and ge==expect and gd==desc): c.close(); sys.exit(2)
c.write32(el3warm.MB_REQ,0); time.sleep(0.2); c.write32(el3warm.MB_REQ,el3warm.MAGIC); time.sleep(0.2)
print("REQ=%s NDESC=%d -> %s"%(hex(c.read32(el3warm.MB_REQ)),ndesc,"ARMED" if c.read32(el3warm.MB_REQ)==el3warm.MAGIC else "FAIL"))
print("DONE=%s STATUS=%s"%(hex(c.read32(el3warm.MB_DONE)),hex(c.read32(el3warm.MB_STATUS))))
c.close()

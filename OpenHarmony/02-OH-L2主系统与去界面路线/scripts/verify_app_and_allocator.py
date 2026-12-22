import hashlib, struct, sys
try:
    import lz4.block
    have=True
except Exception as e:
    have=False; print("lz4 module:", e)
app=open(r"<workdir>\work\compress_pr_app.bin","rb").read()
print("app size", len(app), "sha256", hashlib.sha256(app).hexdigest())
c=open(r"<workdir>\analysis\comps\06_compress_pr.bin","rb").read()
print("container size", len(c))
raw,cmp_=struct.unpack_from("<II",c,0)
print("hdr raw=%d cmp=%d"%(raw,cmp_))
if have:
    out=lz4.block.decompress(c[0x800:0x800+cmp_], uncompressed_size=raw)
    print("decompressed", len(out), "match_app", out==app, "sha", hashlib.sha256(out).hexdigest())
# SMU_AllocMemory 入口
off=0x11D345340-0x11CA36000
print("SMU_AllocMemory offset", hex(off), "bytes", app[off:off+16].hex())
# 附近几个已知点
for va,name in [(0x11D34BF6C,"7471MB imm"),(0x11D3462A0,"attr->bank"),(0x11D348490,"alloc_slot")]:
    o=va-0x11CA36000
    print(f"{name} VA 0x{va:x} off 0x{o:x} bytes {app[o:o+12].hex()}")

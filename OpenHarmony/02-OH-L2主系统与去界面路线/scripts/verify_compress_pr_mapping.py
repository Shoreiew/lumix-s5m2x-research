import struct
p=r"<workdir>\work\compress_pr_app.bin"
d=open(p,"rb").read()
print("size", len(d), hex(len(d)))
# 期望 VA 0x11D34BF6C -> offset 0x915F6C
for off in (0x915F6C-16, 0x915F6C, 0x915F6C+16):
    print(f"0x{off:08x}: {d[off:off+16].hex()}")
va=0x11D34BF6C; base=0x11CA36000
print("offset =", hex(va-base))
# 扫一下 movz x1,#0x1D2F 的编码 D283A5E1
pat=struct.pack("<I",0xD283A5E1)
idx=[]; s=0
while True:
    i=d.find(pat,s)
    if i<0: break
    idx.append(i); s=i+1
print("movz x1,#0x1D2F hits:", [hex(x) for x in idx][:10])
# 也扫 0x1D2F 作为立即数的其它形式
print("raw 0x1D2F LE hits:", [hex(i) for i in range(len(d)) if d[i:i+2]==b"\x2f\x1d"][:10])

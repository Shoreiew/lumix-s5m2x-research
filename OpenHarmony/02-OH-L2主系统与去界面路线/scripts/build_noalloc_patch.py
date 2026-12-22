import hashlib, struct, sys, os
sys.path.insert(0, r"<workdir>\work\upd_tools")
import lz4.block

SRC = r"<workdir>\analysis\comps\06_compress_pr.bin"
OUT = r"<workdir>\work\patch\06_compress_pr_noalloc.bin"
os.makedirs(os.path.dirname(OUT), exist_ok=True)

c = open(SRC,"rb").read()
raw, cmp_ = struct.unpack_from("<II", c, 0)
app = bytearray(lz4.block.decompress(c[0x800:0x800+cmp_], uncompressed_size=raw))
print("orig app", len(app), "sha", hashlib.sha256(bytes(app)).hexdigest())

BASE = 0x11CA36000
off = 0x11D345340 - BASE
print("patch offset", hex(off), "before", app[off:off+8].hex())
# mov x0, #-255  (MOVN X0,#0xFE) ; ret
patch = bytes.fromhex("c01f8092" "c0035fd6")
app[off:off+8] = patch
print("after ", app[off:off+8].hex())

body = lz4.block.compress(bytes(app), mode="high_compression", compression=12, store_size=False)
cont = struct.pack("<II", len(app), len(body)) + b"\x00"*(0x800-8) + body
cont = cont + b"\xff"*(len(c)-len(cont))
print("new container", len(cont), "packed", len(body), "fits", len(cont)==len(c))
open(OUT,"wb").write(cont)

# 自检：解回来确认补丁在
chk = lz4.block.decompress(cont[0x800:0x800+len(body)], uncompressed_size=len(app))
print("roundtrip ok", chk[off:off+8].hex() == patch.hex())
print("sha(new container)", hashlib.sha256(cont).hexdigest())
print("written", OUT)

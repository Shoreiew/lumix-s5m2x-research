#!/usr/bin/env python3
import struct
from pathlib import Path
d = sorted(Path("/home/<user>/emu-power/runs").glob("arri-arri3b-*/qemuwork/memlo.elf"))[-1]
f = d.open("rb")
b = f.read(0x2000)
phoff = struct.unpack_from("<Q", b, 0x20)[0]
phentsize = struct.unpack_from("<H", b, 0x36)[0]
phnum = struct.unpack_from("<H", b, 0x38)[0]
segs = []
for i in range(phnum):
    o = phoff + i * phentsize
    if struct.unpack_from("<I", b, o)[0] != 1:
        continue
    _, _, p_offset, _, p_paddr, p_filesz, _, _ = struct.unpack_from("<IIQQQQQQ", b, o)
    segs.append((p_paddr, p_filesz, p_offset))
pat = bytes.fromhex("0000008000000080")
hits = []
for paddr, filesz, off in segs:
    CH = 0x2000000
    pos = 0
    ov = b""
    while pos < filesz:
        n = min(CH, filesz - pos)
        f.seek(off + pos)
        buf = ov + f.read(n)
        ab = paddr + pos - len(ov)
        s = 0
        while True:
            i = buf.find(pat, s)
            if i < 0:
                break
            hits.append(ab + i)
            s = i + 1
        ov = buf[-15:]
        pos += n
print("desc-pattern hits:", len(hits))
for i, h in enumerate(hits[:24]):
    for paddr, filesz, off in segs:
        if paddr <= h and h + 0x60 <= paddr + filesz:
            f.seek(off + (h - paddr))
            blk = f.read(0x60)
            print("desc[%d] @%#x:" % (i, h))
            for k in range(0, 0x60, 16):
                u64 = struct.unpack_from("<2Q", blk, k)
                tag = " ".join("ptr=f%#x" % (v - 0x11CA36000) for v in u64 if 0x11E700000 <= v < 0x11E800000)
                print("   +%02x %s %s" % (k, blk[k:k + 16].hex(" "), tag))
            break
f.close()
print("DESCSCAN DONE")

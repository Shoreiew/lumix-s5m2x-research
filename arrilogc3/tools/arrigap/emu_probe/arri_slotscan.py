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
# ptr(rec104) + 8 zeros + record header
pat = struct.pack("<Q", 0x11E748620) + b"\x00" * 8 + bytes.fromhex("310e0a00")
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
        ov = buf[-19:]
        pos += n
print("gamma-set-slot hits:", len(hits))
seen = {}
for h in hits[:60]:
    for paddr, filesz, off in segs:
        if paddr <= h - 0x30 and h + 0x30 <= paddr + filesz:
            f.seek(off + (h - 0x30 - paddr))
            blk = f.read(0x70)
            key = blk[:0x10].hex(" ")
            rec_ptr = struct.unpack_from("<Q", blk, 0x30)[0]
            # record copy: hdr@+0x40
            y = struct.unpack_from("<4H", blk, 0x40 + 0x6E)
            yend = struct.unpack_from("<H", blk, 0x40 + 0x6E + 0x60)[0]
            seen.setdefault(key, []).append((h, rec_ptr, y, yend))
            break
print("distinct descriptor prefixes:", len(seen))
for k, v in seen.items():
    h, rec_ptr, y, yend = v[0]
    print("prefix %s  count=%d  first@%#x recptr=f%#x Y[0..3]=%s Yend=%d" % (
        k, len(v), h, rec_ptr - 0x11CA36000, [hex(x) for x in y], yend))
f.close()
print("SLOTSCAN DONE")

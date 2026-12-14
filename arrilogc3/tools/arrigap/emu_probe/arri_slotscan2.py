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
hdr = bytes.fromhex("310e0a0000000000")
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
            i = buf.find(hdr, s)
            if i < 0:
                break
            hits.append(ab + i)
            s = i + 1
        ov = buf[-7:]
        pos += n
print("rec copies in memlo:", len(hits))
groups = {}
for h in hits:
    for paddr, filesz, off in segs:
        if paddr <= h - 0x40 and h + 0xD8 <= paddr + filesz:
            f.seek(off + (h - 0x40 - paddr))
            blk = f.read(0x118)
            # source ptr: scan [h-0x40, h) for u64 in record VA range
            src = None
            for k in range(0, 0x40, 8):
                v = struct.unpack_from("<Q", blk, k)[0]
                if 0x11E700000 <= v < 0x11E800000:
                    src = v
            y = struct.unpack_from("<49H", blk, 0x40 + 0x6E)
            x = struct.unpack_from("<49H", blk, 0x40 + 0xC)
            key = (src, x[:4], y[:4], y[-1])
            groups.setdefault(key, []).append((h, blk[:0x40]))
            break
print("groups:", len(groups))
for (src, x4, y4, yend), v in sorted(groups.items(), key=lambda kv: kv[1][0][0]):
    blk = v[0][1]
    print("rec@%#x src=%s n=%d X04=%s Y04=%s Yend=%d pre40=%s" % (
        v[0][0], ("f%#x" % (src - 0x11CA36000)) if src else None, len(v),
        [hex(t) for t in x4], [hex(t) for t in y4], yend, blk.hex(" ")))
f.close()
print("SLOTSCAN2 DONE")

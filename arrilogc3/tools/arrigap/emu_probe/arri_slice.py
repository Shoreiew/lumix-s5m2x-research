#!/usr/bin/env python3
import struct, sys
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
def rd(pa, n):
    for paddr, filesz, off in segs:
        if paddr <= pa and pa + n <= paddr + filesz:
            f.seek(off + (pa - paddr))
            return f.read(n)
    return None
out = Path("/home/<user>/emu-power/runs/arri_slices"); out.mkdir(exist_ok=True)
regions = [
    ("blk0_9a00.bin", 0x410C8AD00, 0x9A00),
    ("blk1_9a00.bin", 0x410C94700, 0x9A00),
    ("ctxarea.bin", 0x415CA5800, 0x3400),
    ("heap_scan.bin", 0x410C00000 - 0x400000000 + 0x400000000, 0x100000),
]
for name, pa, n in regions:
    b2 = rd(pa, n)
    (out / name).write_bytes(b2 or b"")
    print(name, pa, n, len(b2 or b""))
f.close()
print("SLICES DONE")

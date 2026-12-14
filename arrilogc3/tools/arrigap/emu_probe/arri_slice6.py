#!/usr/bin/env python3
import struct
from pathlib import Path
d = sorted(Path("/home/<user>/emu-power/runs").glob("arri-xp6-*/qw/ram_heap.elf"))[-1]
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
out = Path("/home/<user>/emu-power/runs/arri_slices6"); out.mkdir(exist_ok=True)
for name, pa, n in [
    ("gblk0.bin", 0x410C8AAF4, 0x290),
    ("gblk8.bin", 0x411677B48, 0x400),
    ("fam2_area.bin", 0x4172D9500, 0x1A00),
    ("famA_head.bin", 0x415CA6580, 0x400),
]:
    x = rd(pa, n)
    (out / name).write_bytes(x or b"")
    print(name, hex(pa), len(x or b""))
f.close()
print("SLICES6 DONE")

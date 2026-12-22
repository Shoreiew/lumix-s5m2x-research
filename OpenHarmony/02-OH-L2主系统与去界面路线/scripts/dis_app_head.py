import capstone, struct
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

# 1) app entry stub: first 64 instructions
print("--- app head (entry stub) ---")
for ins in md.disasm(app[:256], base):
    print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")

# 2) who branches to thunk 0x11d3c1710 / who references orchestrator as data
bl = {}
for off in range(0, len(app) - 3, 4):
    w = app[off] | (app[off+1] << 8) | (app[off+2] << 16) | (app[off+3] << 24)
    if (w & 0xFC000000) in (0x94000000, 0x14000000):
        imm26 = w & 0x3FFFFFF
        if imm26 & 0x2000000: imm26 -= 0x4000000
        bl.setdefault(base + off + (imm26 << 2), []).append(("b" if (w>>26)==5 else "bl", base + off))
for tgt in (0x11d3c1710,):
    hits = bl.get(tgt, [])
    print(f"\nB/BL -> 0x{tgt:x}: {len(hits)} " + ", ".join(f"{k}@0x{c:x}" for k, c in hits))

for va in (0x11cb68040, 0x11d3d6ea0, 0x11cf43470, 0x11d3d6e80):
    pat = struct.pack("<Q", va)
    hits = []
    i = app.find(pat)
    while i != -1:
        hits.append(base + i); i = app.find(pat, i + 1)
    print(f"ptr-data 0x{va:x}: {len(hits)} at " + ", ".join(f"0x{h:x}" for h in hits[:8]))

# 3) file tail: what's after the last code (check end of image)
print("\nfile size 0x%x" % len(app))
print("tail 64 bytes:", app[-64:].hex())

import capstone, struct
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

def rd(off, n):
    return app[off: off+n]

# 1) literal pool at 0x11d3d6f00: global pointer used by CPU_ON wrapper gate
p = struct.unpack("<Q", rd(0x11d3d6f00 - base, 8))[0]
print(f"glob ptr @0x11d3d6f00 = 0x{p:x}  -> gate flag addr = 0x{p + 0x4044:x}")
# also dump neighbors
for i in range(0x11d3d6e74, 0x11d3d6f10, 8):
    v = struct.unpack("<Q", rd(i - base, 8))[0]
    print(f"  [0x{i:x}] = 0x{v:x}")

# 2) disassemble boot orchestrator region containing both CPU_ON callers
def dis(va_lo, va_hi, label=""):
    off = va_lo - base
    code = app[off: off + (va_hi - va_lo)]
    print(f"--- dis {label} VA 0x{va_lo:x}..0x{va_hi:x} ---")
    for ins in md.disasm(code, va_lo):
        print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")

dis(0x11cb67e00, 0x11cb68330, "boot orchestrator")

# 3) BL and B target scan for the other wrappers
bl = {}
for off in range(0, len(app) - 3, 4):
    w = app[off] | (app[off+1] << 8) | (app[off+2] << 16) | (app[off+3] << 24)
    if (w & 0xFC000000) in (0x94000000, 0x14000000):
        imm26 = w & 0x3FFFFFF
        if imm26 & 0x2000000:
            imm26 -= 0x4000000
        target = base + off + (imm26 << 2)
        kind = "bl" if (w & 0xFC000000) == 0x94000000 else "b "
        bl.setdefault(target, []).append((kind, base + off))

for tgt in (0x11d3d6e80, 0x11d3d6e84, 0x11d3d6e88, 0x11cf43470, 0x11cf43460):
    hits = bl.get(tgt, [])
    print(f"B/BL -> 0x{tgt:x}: {len(hits)} " + ", ".join(f"{k}0x{c:x}" for k, c in hits[:40]))

# 4) raw 8-byte LE data references to these VAs (function pointers)
for va in (0x11cf43470, 0x11d3d6e84, 0x11d3d6ea0, 0x11d208a10, 0x11d208a80):
    pat = struct.pack("<Q", va)
    hits = []
    i = app.find(pat)
    while i != -1:
        hits.append(i)
        i = app.find(pat, i + 1)
    print(f"data word 0x{va:x}: {len(hits)} hit(s) at file off " + ", ".join(f"0x{h:x}(VA 0x{base+h:x})" for h in hits[:10]))

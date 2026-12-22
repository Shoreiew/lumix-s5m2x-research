import capstone, struct
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

def hexdump(va_lo, va_hi):
    off = va_lo - base
    chunk = app[off: off + (va_hi - va_lo)]
    print(f"--- hex VA 0x{va_lo:x}..0x{va_hi:x} ---")
    for i in range(0, len(chunk), 16):
        row = chunk[i:i+16]
        print(f"  0x{va_lo+i:x}: " + " ".join(f"{b:02x}" for b in row))

def dis(va_lo, va_hi, label=""):
    off = va_lo - base
    code = app[off: off + (va_hi - va_lo)]
    print(f"--- dis {label} VA 0x{va_lo:x}..0x{va_hi:x} ---")
    for ins in md.disasm(code, va_lo):
        print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")

hexdump(0x11d3d6e74, 0x11d3d6e94)
dis(0x11d3d6e88, 0x11d3d6ea0, "fnA?")
dis(0x11d3d6ea0, 0x11d3d6f00, "CPU_ON wrapper?")

# BL scan: collect all bl targets in the whole image
bl_targets = {}
for off in range(0, len(app) - 3, 4):
    w = app[off] | (app[off+1] << 8) | (app[off+2] << 16) | (app[off+3] << 24)
    if (w & 0xFC000000) == 0x94000000:
        imm26 = w & 0x3FFFFFF
        if imm26 & 0x2000000:
            imm26 -= 0x4000000
        target = base + off + (imm26 << 2)
        bl_targets.setdefault(target, []).append(base + off)

for tgt in (0x11d3d6ea0, 0x11d3d6e88, 0x11d3d6e8c, 0x11d3d6e90, 0x11cf43470, 0x11d208a10, 0x11d208a80, 0x11da39030, 0x11da38f70, 0x11da38f00):
    callers = bl_targets.get(tgt, [])
    print(f"BL -> 0x{tgt:x}: {len(callers)} call(s) at " + ", ".join(f"0x{c:x}" for c in callers[:40]))

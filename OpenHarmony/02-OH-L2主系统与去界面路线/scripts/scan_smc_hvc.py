# Scan compress_pr_app.bin for SMC/HVC call sites (ARM64, aligned), window-disassemble each hit.
import capstone, struct, sys

app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
n = len(app)
assert n % 4 == 0 or True

smc_hits, hvc_hits = [], []
for off in range(0, n - 3, 4):
    w = app[off] | (app[off+1] << 8) | (app[off+2] << 16) | (app[off+3] << 24)
    if (w & 0xFFE0001F) == 0xD4000002:
        hvc_hits.append((base + off, off, w))
    elif (w & 0xFFE0001F) == 0xD4000003:
        smc_hits.append((base + off, off, w))

print(f"total bytes {n}")
print(f"SMC aligned hits: {len(smc_hits)}")
for va, off, w in smc_hits:
    print(f"  SMC VA 0x{va:x} off 0x{off:x} insn 0x{w:08x} imm16={((w>>5)&0xFFFF)}")
print(f"HVC aligned hits: {len(hvc_hits)}")
for va, off, w in hvc_hits:
    print(f"  HVC VA 0x{va:x} off 0x{off:x} insn 0x{w:08x} imm16={((w>>5)&0xFFFF)}")

md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

def window(va, off, before=64, after=8):
    """disassemble forward from hit-4*before, print all, mark hit line"""
    start_off = max(0, off - before*4)
    start_va = base + start_off
    code = app[start_off: off + after*4]
    out = []
    end_va = base + off  # address of the SMC/HVC itself
    for ins in md.disasm(code, start_va):
        mark = " <<<< SMC" if ins.address == end_va else (" <<<< HVC" if ins.address == end_va else "")
        out.append(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}{mark}")
        if ins.address >= end_va:
            break
    return out

with open(r"<workdir>\OH-L2\scripts\_smc_scan_out.txt", "w") as f:
    for kind, hits in (("SMC", smc_hits), ("HVC", hvc_hits)):
        for va, off, w in hits:
            f.write(f"===== {kind} VA 0x{va:x} (off 0x{off:x}) insn 0x{w:08x} imm16={((w>>5)&0xFFFF)} =====\n")
            for line in window(va, off):
                f.write(line + "\n")
            f.write("\n")
print("window dump written to scripts/_smc_scan_out.txt")

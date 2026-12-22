import capstone, struct
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

def dis_resilient(va_lo, va_hi, label=""):
    off = va_lo - base
    print(f"--- dis-resilient {label} VA 0x{va_lo:x}..0x{va_hi:x} ---")
    cur = va_lo
    while cur < va_hi:
        code = app[cur - base: va_hi - base]
        got = False
        for ins in md.disasm(code, cur):
            print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")
            cur = ins.address + ins.size
            got = True
            if cur >= va_hi:
                break
        if not got:
            print(f"  0x{cur:x}: .word  (pool/data: " + app[cur-base:cur-base+8].hex() + ")")
            cur += 4

dis_resilient(0x11cb67ea0, 0x11cb68350, "boot orchestrator full")

# find all literal-pool occurrences of the shared-area pointer 0x0D150000
pat = struct.pack("<Q", 0x0D150000)
hits = []
i = app.find(pat)
while i != -1:
    hits.append(i)
    i = app.find(pat, i + 1)
print(f"\nliteral 0x0D150000 pool occurrences: {len(hits)} at VA " + ", ".join(f"0x{base+h:x}" for h in hits))

# usage map: for each pool occurrence, disassemble backwards a little is hard; instead scan code
# for ldr w?, [x?, #0x4044] / ldr w?, [x?, #0x44] with preceding add x?, x?, #0x4000 —
# simpler: find all encodings of ldr w?,[x?,#0x4044]: ldr wt, [xn, #imm12] scaled by 4:
# 0xB9400000 | (imm12<<10) | (Rn<<5) | Rt, imm12 = 0x4044/4 = 0x1011
imm = 0x4044 // 4
ldr_hits = []
for off in range(0, len(app) - 3, 4):
    w = app[off] | (app[off+1] << 8) | (app[off+2] << 16) | (app[off+3] << 24)
    if (w & 0xFFC00000) == 0xB9400000 and ((w >> 10) & 0xFFF) == imm:
        rn = (w >> 5) & 0x1F
        ldr_hits.append((base + off, rn))
print(f"\nldr w?, [x?, #0x4044] sites: {len(ldr_hits)}")
for va, rn in ldr_hits:
    print(f"  0x{va:x}  (Rn=x{rn})")
    # disasm 10 before
    dis_resilient(va - 0x28, va + 8, "ctx")

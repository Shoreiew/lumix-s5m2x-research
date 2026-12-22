import capstone, struct
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

def dis_resilient(va_lo, va_hi, label=""):
    print(f"--- {label} VA 0x{va_lo:x}..0x{va_hi:x} ---")
    cur = va_lo
    while cur < va_hi:
        code = app[cur - base: va_hi - base]
        got = False
        for ins in md.disasm(code, cur):
            print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")
            cur = ins.address + ins.size
            got = True
            if cur >= va_hi: break
        if not got:
            print(f"  0x{cur:x}: .word (" + app[cur-base:cur-base+8].hex() + ")")
            cur += 4

# verify suspicious ldr at 0x11cb682cc..0x11cb682f4
print("raw bytes 0x11cb682c8:", app[0x11cb682c8-base:0x11cb682f8-base].hex())

# helper functions
dis_resilient(0x11d3c1440, 0x11d3c1480, "log fns")
dis_resilient(0x11da39030, 0x11da390c0, "table read fn")
dis_resilient(0x11d22d250, 0x11d22d2a0, "flash check fn")
dis_resilient(0x11ca36d24, 0x11ca36d60, "write fn")
dis_resilient(0x11ca3625c, 0x11ca36290, "memset fn")
dis_resilient(0x11ca36aec, 0x11ca36b10, "log2 fn")
dis_resilient(0x11ca36b0c, 0x11ca36b40, "log3 fn")

# CPU_OFF module and tail call site
dis_resilient(0x11cf43100, 0x11cf43240, "power module 1 (calls SYSTEM_OFF wrapper)")
dis_resilient(0x11d3c16e0, 0x11d3c1730, "tail-call site into CPU_OFF")

# pools of orchestrator
print("\norchestrator pools:")
for va in range(0x11cb683c0, 0x11cb68408, 8):
    v = struct.unpack("<Q", app[va-base: va-base+8])[0]
    print(f"  [0x{va:x}] = 0x{v:x}")

# BL callers
bl = {}
for off in range(0, len(app) - 3, 4):
    w = app[off] | (app[off+1] << 8) | (app[off+2] << 16) | (app[off+3] << 24)
    if (w & 0xFC000000) == 0x94000000:
        imm26 = w & 0x3FFFFFF
        if imm26 & 0x2000000: imm26 -= 0x4000000
        bl.setdefault(base + off + (imm26 << 2), []).append(base + off)
for tgt in (0x11cb68040, 0x11cb67f90, 0x11cb67f40, 0x11cb67cd0, 0x11cb67d30, 0x11cb67db0, 0x11cb679a0, 0x11cb679c0, 0x11d2087e0, 0x11d2088c0, 0x11d208930, 0x11d2089a0):
    c = bl.get(tgt, [])
    print(f"BL -> 0x{tgt:x}: {len(c)} at " + ", ".join(f"0x{x:x}" for x in c[:20]))

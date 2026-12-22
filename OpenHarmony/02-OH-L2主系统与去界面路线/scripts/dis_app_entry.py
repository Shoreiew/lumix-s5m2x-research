import capstone
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False
def dis(va_lo, va_hi, label=""):
    print(f"--- {label} VA 0x{va_lo:x}..0x{va_hi:x} ---")
    cur = va_lo
    while cur < va_hi:
        code = app[cur - base: va_hi - base]
        got = False
        for ins in md.disasm(code, cur):
            print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")
            cur = ins.address + ins.size; got = True
            if cur >= va_hi: break
        if not got:
            print(f"  0x{cur:x}: .word (" + app[cur-base:cur-base+8].hex() + ")"); cur += 4
dis(0x11d5e6280, 0x11d5e6380, "app entry (compress_pr+0xBB0280)")

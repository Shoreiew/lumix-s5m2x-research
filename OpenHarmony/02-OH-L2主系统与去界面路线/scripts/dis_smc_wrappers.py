import capstone
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

def dis(va_lo, va_hi, label=""):
    off = va_lo - base
    code = app[off: off + (va_hi - va_lo)]
    print(f"--- {label} VA 0x{va_lo:x}..0x{va_hi:x} (off 0x{off:x}) ---")
    for ins in md.disasm(code, va_lo):
        print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")

# the two SMC wrappers around 0x11d3d6e94 / 0x11d3d6ef4
dis(0x11d3d6e78, 0x11d3d6f10, "wrappers")
# CPU_OFF wrapper at 0x11cf43460
dis(0x11cf43460, 0x11cf43480, "cpuoff tail")
# CPU_ON caller 0x11D208A10 (per analysis 329: reads table, takes +0x50/+0x90)
dis(0x11d208880, 0x11d208b00, "caller 0x11d208a10 region")
# data-false-positive check: hexdump around each
import struct
for va in (0x11e9edb50, 0x11ea84b34, 0x11e3dee18, 0x11e3e53e8, 0x11e82ef1c, 0x11e9e9a88, 0x11ea7a648, 0x11ea987ac):
    off = va - base
    chunk = app[off-32: off+32]
    print(f"--- data check VA 0x{va:x} ---")
    print("  " + chunk.hex())

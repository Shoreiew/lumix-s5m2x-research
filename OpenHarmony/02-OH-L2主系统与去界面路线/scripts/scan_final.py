import capstone, struct
app = open(r"<workdir>\work\compress_pr_app.bin", "rb").read()
base = 0x11CA36000
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
md.detail = False

# 1) thunk as data pointer
for va in (0x11d3c1710, 0x11d3c16e0, 0x11d3c16f0, 0x11d3c1700):
    pat = struct.pack("<Q", va)
    hits = []
    i = app.find(pat)
    while i != -1:
        hits.append(base + i); i = app.find(pat, i + 1)
    print(f"ptr-data 0x{va:x}: {len(hits)} at " + ", ".join(f"0x{h:x}" for h in hits[:8]))

# 2) context around orchestrator registration 0x11d1a29b0
print("\n--- hex around 0x11d1a29b0 ---")
for i in range(0x11d1a2980, 0x11d1a2a00, 8):
    v = struct.unpack("<Q", app[i-base:i-base+8])[0]
    print(f"  [0x{i:x}] = 0x{v:x}")

def dis(va_lo, va_hi, label=""):
    print(f"--- {label} ---")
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

dis(0x11d1a2960, 0x11d1a29c0, "code before/after ptr 0x11d1a29b0")
dis(0x11d2087e0, 0x11d208830, "loader A 0x11d2087e0")

# 3) who is at 0x11d1a29b0's table: dump 0x40 bytes as ptrs
print("\n--- table entries around 0x11d1a29b0 ---")
for i in range(0x11d1a2960, 0x11d1a2a40, 8):
    v = struct.unpack("<Q", app[i-base:i-base+8])[0]
    print(f"  [0x{i:x}] = 0x{v:x}")

try:
    import capstone
    print("capstone", capstone.__version__)
except Exception as e:
    print("no capstone:", e); raise SystemExit
import capstone
app=open(r"<workdir>\work\compress_pr_app.bin","rb").read()
base=0x11CA36000
def dis(va, n=64):
    off=va-base
    md=capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    md.detail=False
    code=app[off:off+n*4]
    print(f"--- VA 0x{va:x} (off 0x{off:x}) ---")
    for ins in md.disasm(code, va):
        print(f"  0x{ins.address:x}: {ins.mnemonic:<8} {ins.op_str}")
        if ins.mnemonic in ("ret","br","b") and n>0:
            pass
dis(0x11D345340, 40)

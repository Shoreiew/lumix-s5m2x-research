import capstone
app=open(r"<workdir>\work\compress_pr_app.bin","rb").read()
base=0x11CA36000
md=capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
start=0x11d345340; end=0x11d345700
code=app[start-base:end-base]
ins=list(md.disasm(code, start))
print("instructions:", len(ins))
# 打印所有 ret 及其前 4 条
for i,x in enumerate(ins):
    if x.mnemonic=="ret":
        print(f"--- ret @0x{x.address:x} ---")
        for y in ins[max(0,i-5):i+1]:
            print(f"   0x{y.address:x}: {y.mnemonic:<8} {y.op_str}")
print("\n=== 错误路径 0x11d345420-0x11d3454a0 ===")
for y in ins:
    if 0x11d345420 <= y.address <= 0x11d3454a0:
        print(f"   0x{y.address:x}: {y.mnemonic:<8} {y.op_str}")

import os, struct, glob

files = []
files += sorted(glob.glob(r"<workdir>\analysis\comps\*.bin"))
files += [r"<workdir>\work\upd_tools\out\v27_plain\01_loader1.bin",
          r"<workdir>\work\smcentry\bootmon_27_full.bin",
          r"<workdir>\work\compress_pr_app.bin"]

known = {
    0x480000000:"RAW_RCM#1 / 2GiB边界",
    0x486400000:"RAW_RCM#2",
    0x4C27E0000:"video帧环(EL3)",
    0x4AC000000:"IPC描述块",
    0x4AC100000:"IPC buf",
    0x4ACF08000:"audio",
    0x5EC18C000:"YC#114",
    0x5F2BA8000:"YC#113",
    0x5F95C4000:"YC#112",
    0x5FFFE0000:"池尾",
    0x42D0E0000:"SMU池基址",
    0x1D2F00000:"7471MiB",
}
LO,HI = 0x480000000, 0x600000000

for p in files:
    if not os.path.exists(p): continue
    d = open(p,"rb").read()
    name = os.path.basename(p)
    found = []
    for off in range(0, len(d)-8, 8):
        v = struct.unpack_from("<Q", d, off)[0]
        if v in known:
            found.append((off, v, "KNOWN:"+known[v]))
        elif LO <= v < HI:
            found.append((off, v, "range"))
    # dedupe by value keeping first offset
    seen = {}
    for off,v,tag in found:
        seen.setdefault(v, (off,tag))
    if seen:
        print(f"\n### {name} ({len(d):,} B)")
        for v,(off,tag) in sorted(seen.items(), key=lambda kv: kv[1][0])[:25]:
            ctx = d[max(0,off-16):off+24].hex()
            print(f"  off=0x{off:08x}  val=0x{v:x}  [{tag}]  ctx={ctx}")

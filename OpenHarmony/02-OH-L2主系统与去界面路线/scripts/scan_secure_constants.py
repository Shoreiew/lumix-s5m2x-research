import os, struct, collections, io, json

roots = [
    r"<workdir>\work\alldiff\dump",
    r"<workdir>\work\unpacked",
]
targets = []
for r in roots:
    if not os.path.isdir(r):
        continue
    for dp, dn, fn in os.walk(r):
        for f in fn:
            if f.lower().endswith(".bin"):
                p = os.path.join(dp, f)
                sz = os.path.getsize(p)
                if sz >= 4096:
                    targets.append((p, sz))
print("candidate bins:", len(targets))

LO, HI = 0x480000000, 0x600000000
rows = []
for p, sz in targets:
    try:
        d = open(p, "rb").read()
    except Exception as e:
        continue
    hits32 = collections.Counter()
    hits64 = collections.Counter()
    # 32-bit LE constants
    for off in range(0, len(d) - 4, 4):
        v = struct.unpack_from("<I", d, off)[0]
        if LO <= v < HI:
            hits32[v] += 1
    # 64-bit LE constants (aligned 8)
    for off in range(0, len(d) - 8, 8):
        v = struct.unpack_from("<Q", d, off)[0]
        if LO <= v < HI:
            hits64[v] += 1
    if hits32 or hits64:
        rows.append((os.path.basename(p), sz, hits32, hits64))

print("\n=== files referencing >= 0x4_80000000 ===")
for name, sz, h32, h64 in rows:
    print(f"\n{name}  ({sz:,} B)")
    if h64:
        print("  64-bit:", ", ".join(f"0x{v:x}x{c}" for v, c in h64.most_common(12)))
    if h32:
        print("  32-bit:", ", ".join(f"0x{v:x}x{c}" for v, c in h32.most_common(20)))

# -*- coding: utf-8 -*-
"""164: compare S1M2 ARRI LogC3 208B records vs S5M2X V-Log 208B record."""
import struct, hashlib, json, os

APP = r"work/compress_pr_app.bin"
ARR = r"work\arrilog\arrilog-extract"
OUT = r"work\arrilogport"

def load(path):
    return open(path, "rb").read()

def parse(rec):
    assert len(rec) == 208, len(rec)
    n = rec[0]
    X = list(struct.unpack_from("<49H", rec, 12))
    Y = list(struct.unpack_from("<49H", rec, 110))
    return n, X, Y

def hx(rec, n=12):
    return " ".join("%02X" % b for b in rec[:n])

app = load(APP)
vlog = app[0x1D12A30:0x1D12A30+0xD0]
off = load(os.path.join(ARR, "LogC3-EI800-DR-Boost-off.bin"))
on  = load(os.path.join(ARR, "LogC3-EI800-DR-Boost-on.bin"))

recs = {"VLog-S5M2X": vlog, "ARRI-off": off, "ARRI-on": on}

print("=== 1. headers (first 16 bytes) ===")
for k, r in recs.items():
    print("%-12s %s  sha256=%s" % (k, hx(r, 16), hashlib.sha256(r).hexdigest()[:16]))

print("\n=== 2. byte-by-byte diff header 0..11 ===")
for i in range(12):
    print("  +%02d  VLog=%02X  off=%02X  on=%02X" % (i, vlog[i], off[i], on[i]))

print("\n=== 3. fields as u16/u32 ===")
for k, r in recs.items():
    u16_8  = struct.unpack_from("<H", r, 8)[0]
    s16_8  = struct.unpack_from("<h", r, 8)[0]
    u16_10 = struct.unpack_from("<H", r, 10)[0]
    u32_8  = struct.unpack_from("<I", r, 8)[0]
    print("%-12s [8:10]u16=%5d s16=%6d [10:12]u16=%5d [8:12]u32=%d" % (k, u16_8, s16_8, u16_10, u32_8))

print("\n=== 4. node arrays ===")
data = {}
for k, r in recs.items():
    n, X, Y = parse(r)
    data[k] = (X, Y)
    print("%-12s n=%d X[0]=%d X[-1]=%d Y[0]=%d Y[-1]=%d Ymax=%d" % (k, n, X[0], X[-1], Y[0], Y[-1], max(Y)))

print("\n=== 5. X node diff (ARRI vs VLog) ===")
Xv, Yv = data["VLog-S5M2X"]
for name in ("ARRI-off", "ARRI-on"):
    Xa, Ya = data[name]
    print(name, "X identical:", Xa == Xv)
    print("  dX:", [a-b for a, b in zip(Xa, Xv)])

print("\n=== 6. Y node diff (ARRI - VLog) ===")
for name in ("ARRI-off", "ARRI-on"):
    Xa, Ya = data[name]
    d = [a-b for a, b in zip(Ya, Yv)]
    print(name, "dY:", d)
    print("  min=%d max=%d mean=%.2f rms=%.2f" % (min(d), max(d), sum(d)/len(d),
          (sum(x*x for x in d)/len(d))**0.5))

# CSV check
print("\n=== 7. CSV vs bin ===")
import csv
rows = list(csv.reader(open(os.path.join(ARR, "LogC3-EI800-gamma-knots.csv"), encoding="utf-8")))[1:]
co_in = [int(r[1]) for r in rows]
co_of = [int(r[2]) for r in rows]
co_on = [int(r[3]) for r in rows]
print("CSV knots:", len(rows))
print("off CSV in == bin X:", co_in == data["ARRI-off"][0])
print("off CSV delta == bin Y:", co_of == data["ARRI-off"][1])
print("on  CSV in == bin X:", co_in == data["ARRI-on"][0])
print("on  CSV delta == bin Y:", co_on == data["ARRI-on"][1])

print("\n=== 8. all records at 0x1D0D1A0 (stride 0xD0) ===")
base = 0x1D0D1A0
nmax = 130
seen = {}
rows_out = []
for i in range(nmax):
    o = base + i*0xD0
    if o + 0xD0 > len(app):
        break
    r = app[o:o+0xD0]
    n = r[0]
    X = struct.unpack_from("<49H", r, 12)
    Y = struct.unpack_from("<49H", r, 110)
    key = (tuple(X), tuple(Y))
    rows_out.append(dict(idx=i, off=hex(o), head=hx(r,12), n=n,
                         x0=X[0], x47=X[47], x48=X[48], y0=Y[0], y48=Y[48], ymax=max(Y),
                         ymean=round(sum(Y)/49,1), sha=hashlib.sha256(r).hexdigest()[:8],
                         dup=(key in seen)))
    seen.setdefault(key, i)

# print compact table
print("%3s %-10s %-37s %2s %6s %6s %5s %5s %5s %6s %s" % ("i","offset","head12","n","X48","Y0","Y48","Ymax","Ymean","sha","dup"))
for r in rows_out:
    print("%3d %-10s %-37s %2d %6d %6d %5d %5d %6.1f %s %s" % (
        r["idx"], r["off"], r["head"], r["n"], r["x48"], r["y0"], r["y48"], r["ymax"], r["ymean"], r["sha"], "DUP" if r["dup"] else ""))

# unique headers
from collections import Counter
c = Counter(r["head"] for r in rows_out)
print("\nunique headers:", len(c))
for h, cnt in c.most_common():
    print("  %-37s x%d" % (h, cnt))
print("unique Y arrays:", len(seen), "over", len(rows_out), "records")

json.dump(rows_out, open(os.path.join(OUT, "records_scan.json"), "w"), indent=1)
print("\nsaved records_scan.json")

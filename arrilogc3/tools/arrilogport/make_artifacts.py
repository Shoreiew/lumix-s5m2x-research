# -*- coding: utf-8 -*-
"""164: final artifacts - record diff, patch images, gamut error estimate."""
import struct, os, json, hashlib
import numpy as np

APP = r"work/compress_pr_app.bin"
ARR = r"work\arrilog\arrilog-extract"
OUT = r"work\arrilogport"
PATCH = os.path.join(OUT, "patch")
os.makedirs(PATCH, exist_ok=True)
app = open(APP, "rb").read()
R0 = 0x1D0D1A0
vlog = app[0x1D12A30:0x1D12A30+0xD0]
off = open(os.path.join(ARR, "LogC3-EI800-DR-Boost-off.bin"), "rb").read()
on = open(os.path.join(ARR, "LogC3-EI800-DR-Boost-on.bin"), "rb").read()

def unpack(r):
    return (np.array(struct.unpack_from("<49H", r, 12)),
            np.array(struct.unpack_from("<49H", r, 110)))

Xv, Yv = unpack(vlog); Xo, Yo = unpack(off); Xn, Yn = unpack(on)

print("=== A. byte-level summary ===")
for nm, r in (("VLog", vlog), ("ARRIoff", off), ("ARRIon", on)):
    print("%-8s head=%s  X[0..3]=%s  Y[0..3]=%s  Ymax=%d sha=%s" % (
        nm, " ".join("%02X" % b for b in r[:12]),
        list(Xv[:4]) if nm == "VLog" else list(unpack(r)[0][:4]),
        list(unpack(r)[1][:4]), unpack(r)[1][-1],
        hashlib.sha256(r).hexdigest()[:12]))

print("\n=== B. how many bytes differ (VLog vs ARRI) ===")
for nm, r in (("ARRIoff", off), ("ARRIon", on)):
    d = [i for i in range(0xD0) if r[i] != vlog[i]]
    print("  %s: %d/208 bytes differ; header bytes 0..7 equal: %s; 8..11 equal: %s" % (
        nm, len(d), r[:8] == vlog[:8], r[8:12] == vlog[8:12]))
    print("     first/last diff offsets:", hex(min(d)), hex(max(d)))

print("\n=== C. patch images (keep our header, ARRI X+Y) ===")
for nm, r in (("arrilog_off", off), ("arrilog_on", on)):
    new = bytearray(vlog)
    new[0x0C:0xD0] = r[0x0C:0xD0]
    p = os.path.join(PATCH, "vlog_record_%s.bin" % nm)
    open(p, "wb").write(new)
    print("  %-28s -> %s  sha=%s" % (os.path.basename(p), p, hashlib.sha256(new).hexdigest()[:16]))

# nine-record block for firmware patch: 0x1D12A30..0x1D13180
blk0 = 0x1D12A30
blk = bytearray(app[blk0:blk0 + 9*0xD0])
for k in range(9):
    o = k*0xD0
    src = off if k == 0 else off   # all nine get the same ARRI curve
    blk[o+0x0C:o+0xD0] = src[0x0C:0xD0]
pb = os.path.join(PATCH, "vlog_nine_records_arrilog_off.bin")
open(pb, "wb").write(bytes(blk))
print("  nine-record block (0x1D12A30, %d B) -> %s sha=%s" % (len(blk), pb, hashlib.sha256(bytes(blk)).hexdigest()[:16]))

# also whole-record copy (header replaced too) for reference
p2 = os.path.join(PATCH, "vlog_record_fullcopy_arri_off.bin")
open(p2, "wb").write(off)
print("  full copy        ->", p2)

print("\n=== D. curve table (for CSV) ===")
rows = ["X_vlog,vlog_y,X_arri_off,arri_off_y,X_arri_on,arri_on_y,dY_off,dY_on"]
for i in range(49):
    rows.append("%d,%d,%d,%d,%d,%d,%d,%d" % (Xv[i], Yv[i], Xo[i], Yo[i], Xn[i], Yn[i], Yo[i]-Yv[i], Yn[i]-Yv[i]))
open(os.path.join(OUT, "curves_side_by_side.csv"), "w", encoding="utf-8-sig").write("\n".join(rows))
print("  saved curves_side_by_side.csv")

# interpolated comparison at common X
def plc(X, Y, xq):
    return np.interp(xq, X, Y)
print("\n  common-X comparison (piecewise linear):")
print("  %6s %7s %8s %8s %7s %7s" % ("X", "VLog", "ARRIoff", "ARRIon", "dOff", "dOn"))
for x in (0, 64, 256, 1024, 4096, 15871, 16383):
    a, b, c = plc(Xv, Yv, x), plc(Xo, Yo, x), plc(Xn, Yn, x)
    print("  %6d %7.1f %8.1f %8.1f %7.1f %7.1f" % (x, a, b, c, b-a, c-a))

# ---- E. gamut error estimate ----
def rgb2xyz(prim, wp=(0.3127, 0.3290)):
    (xr, yr), (xg, yg), (xb, yb) = prim
    def XYZ(x, y):
        return np.array([x/y, 1.0, (1-x-y)/y])
    M = np.array([XYZ(xr, yr), XYZ(xg, yg), XYZ(xb, yb)]).T
    W = XYZ(*wp)
    S = np.linalg.solve(M, W)
    return M * S

VG = ((0.730, 0.280), (0.165, 0.840), (0.100, -0.030))
AWG3 = ((0.6840, 0.3130), (0.2210, 0.8480), (0.0861, -0.1020))
AWG4 = ((0.7347, 0.2653), (0.1596, 0.8404), (0.0366, 0.0001))
Mv, Ma3, Ma4 = rgb2xyz(VG), rgb2xyz(AWG3), rgb2xyz(AWG4)

def xyz2lab(XYZ):
    XYZ = np.asarray(XYZ)
    W = np.array([0.95047, 1.0, 1.08883])
    t = XYZ / W
    f = np.where(t > (6/29)**3, np.cbrt(t), t/(3*(6/29)**2) + 4/29)
    return np.array([116*f[...,1]-16, 500*(f[...,0]-f[...,1]), 200*(f[...,1]-f[...,2])])

tests = {
  "18% grey": (0.18, 0.18, 0.18),
  "white": (1, 1, 1),
  "red": (1, 0, 0), "green": (0, 1, 0), "blue": (0, 0, 1),
  "skin(0.8,0.55,0.42)": (0.8, 0.55, 0.42),
  "teal(0.1,0.5,0.6)": (0.1, 0.5, 0.6),
}
print("\n=== E. interpret V-Gamut as ARRI Wide Gamut (no matrix) — error ===")
for gname, Ma in (("AWG3", Ma3), ("AWG4", Ma4)):
    M = np.linalg.solve(Ma, Mv)          # VGamut RGB -> AWG RGB
    print(" -- %s : V-Gamut->%s matrix (row-major, 4dp)" % (gname, gname))
    print(np.round(M, 4))
    print("  colour        dE00-ish(dE76)   AWG-code error")
    for name, rgb in tests.items():
        lin = np.array(rgb, float)
        xyz = Mv @ lin
        awg_true = np.linalg.solve(Ma, xyz)
        awg_naive = lin
        dE = np.linalg.norm(xyz2lab(Ma @ awg_true) - xyz2lab(Ma @ awg_naive))
        print("  %-20s %8.2f        %s" % (name, dE, np.round((awg_naive-awg_true)*1023, 0)))

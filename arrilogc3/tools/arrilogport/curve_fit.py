# -*- coding: utf-8 -*-
"""164: fit VLog/LogC3 formulas to the records; compare curves on common X grid."""
import struct, os
import numpy as np

APP = r"work/compress_pr_app.bin"
ARR = r"work\arrilog\arrilog-extract"

def parse(rec):
    X = np.array(struct.unpack_from("<49H", rec, 12), float)
    Y = np.array(struct.unpack_from("<49H", rec, 110), float)
    return X, Y

app = open(APP, "rb").read()
vlog_b = app[0x1D12A30:0x1D12A30+0xD0]
off_b = open(os.path.join(ARR, "LogC3-EI800-DR-Boost-off.bin"), "rb").read()
on_b = open(os.path.join(ARR, "LogC3-EI800-DR-Boost-on.bin"), "rb").read()

# ---------- formulas ----------
def logc3(x):
    a, b, c, d, e, f, cut = 5.555556, 0.052272, 0.247190, 0.385537, 5.367655, 0.092809, 0.010591
    x = np.asarray(x, float)
    return np.where(x > cut, c*np.log10(np.maximum(a*x+b, 1e-12))+d, e*x+f)

def vlog(x):
    x = np.asarray(x, float)
    return 0.241514*np.log10(x+0.00873)+0.598206

def fit(X, Y, f, smin=1e-4, smax=10.0, name=""):
    """Y = A*f(X*s)+B, LS over A,B for each s; grid + refine."""
    best = None
    for s in np.geomspace(smin, smax, 4000):
        F = f(X*s)
        M = np.vstack([F, np.ones_like(F)]).T
        sol, res, *_ = np.linalg.lstsq(M, Y, rcond=None)
        pred = M @ sol
        rms = float(np.sqrt(np.mean((pred-Y)**2)))
        if best is None or rms < best[0]:
            best = (rms, s, sol[0], sol[1])
    # refine
    rms, s0, A, B = best
    for s in np.linspace(s0*0.98, s0*1.02, 2001):
        F = f(X*s)
        M = np.vstack([F, np.ones_like(F)]).T
        sol, *_ = np.linalg.lstsq(M, Y, rcond=None)
        pred = M @ sol
        r = float(np.sqrt(np.mean((pred-Y)**2)))
        if r < best[0]:
            best = (r, s, sol[0], sol[1])
    rms, s, A, B = best
    print("%-12s  RMS=%.4f codes   A=%.6f  B=%.4f  s=%.8g" % (name, rms, A, B, s))
    return best

print("=== fit each record to its own spec curve: Y = A*f(X*s)+B ===")
Xv, Yv = parse(vlog_b)
Xo, Yo = parse(off_b)
Xn, Yn = parse(on_b)
fit(Xv, Yv, vlog, 1e-5, 1.0, "VLog->VLog")
fit(Xo, Yo, logc3, 1e-5, 10.0, "ARRIoff->LogC3")
fit(Xn, Yn, logc3, 1e-5, 10.0, "ARRIon->LogC3")

# ---------- compare curves on a common X grid ----------
def plc(X, Y, xq):
    return np.interp(xq, X, Y)

grid = np.array([0, 8, 16, 32, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096,
                 6144, 8192, 10240, 12288, 14336, 15871, 16383], float)
print("\n=== Y at common X (piecewise-linear, clamped) ===")
print("%6s %8s %8s %8s %8s %8s" % ("X", "VLog", "ARRIoff", "ARRIon", "dOff", "dOn"))
for x in grid:
    yv = plc(Xv, Yv, x); yo = plc(Xo, Yo, x); yn = plc(Xn, Yn, x)
    print("%6d %8.1f %8.1f %8.1f %8.1f %8.1f" % (x, yv, yo, yn, yo-yv, yn-yv))

print("\n=== Y in 0..1023 fraction, and delta in 'stops' using VLog slope ===")
# VLog local slope assumption: each stop = 0.241514*log10(2)*1023 = 74.4 codes
print("codes per stop (VLog linear region) = %.2f" % (0.241514*np.log10(2)*1023))
for x in [256, 512, 1024, 2048, 3072, 4096, 8192, 12288, 15871]:
    yv = plc(Xv, Yv, x); yo = plc(Xo, Yo, x); yn = plc(Xn, Yn, x)
    print("  X=%5d  dOff=%6.1f (%+.2f stop)  dOn=%6.1f (%+.2f stop)" % (
        x, yo-yv, (yo-yv)/74.4, yn-yv, (yn-yv)/74.4))

# ---------- zero / black behaviour ----------
print("\n=== low end (first 6 knots) ===")
for nm, X, Y in (("VLog", Xv, Yv), ("ARRIoff", Xo, Yo), ("ARRIon", Xn, Yn)):
    print("%-8s" % nm, list(zip(X[:6].astype(int), Y[:6].astype(int))))
    print("         slope0=%.2f  Y(1)=%.2f" % ((Y[1]-Y[0])/(X[1]-X[0]), np.interp(1, X, Y)))

# ---------- where does 18% grey land? assume X18 from each fit ----------
print("\n=== implied scene scale from fits ===")
for nm, X, Y, f in (("VLog", Xv, Yv, vlog), ("ARRIoff", Xo, Yo, logc3), ("ARRIon", Xn, Yn, logc3)):
    rms, s, A, B = fit(X, Y, f, 1e-5, 10 if 'ARRI' in nm else 1, nm+"(refit)")
    # x where scene=0.18 -> X=0.18/s
    print("   %-8s  X(0.18)=%.1f   X(1.0)=%.1f   16383 in scene units=%.2f" % (nm, 0.18/s, 1.0/s, s*16383))

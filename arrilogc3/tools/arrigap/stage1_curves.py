# -*- coding: utf-8 -*-
"""Stage 1: verify the two 208B records, reconstruct the native file mapping, quantify code allocation."""
import json, os, struct
import numpy as np
import arri_core as C

APP = r"work/compress_pr_app.bin"
ARR = r"work\arrilog\arrilog-extract"
OUT = r"work\arrigap"


def parse(rec):
    X = np.array(struct.unpack_from("<49H", rec, 12), float)
    Y = np.array(struct.unpack_from("<49H", rec, 110), float)
    return X, Y


def fit(X, Y, f, smin, smax, name):
    best = None
    for s in np.geomspace(smin, smax, 20000):
        F = f(X * s)
        M = np.vstack([F, np.ones_like(F)]).T
        sol, *_ = np.linalg.lstsq(M, Y, rcond=None)
        pred = M @ sol
        rms = float(np.sqrt(np.mean((pred - Y) ** 2)))
        if best is None or rms < best[0]:
            best = (rms, s, sol[0], sol[1])
    rms, s, A, B = best
    print("%-18s RMS=%.3f codes  A=%.3f  B=%.3f  s=%.9g   -B/A=%.6f" % (name, rms, A, B, s, -B / A))
    return dict(rms=rms, s=float(s), A=float(A), B=float(B), black=-B / A)


app = open(APP, "rb").read()
Xv, Yv = parse(app[0x1D12A30:0x1D12A30 + 0xD0])
Xo, Yo = parse(open(os.path.join(ARR, "LogC3-EI800-DR-Boost-off.bin"), "rb").read())
Xn, Yn = parse(open(os.path.join(ARR, "LogC3-EI800-DR-Boost-on.bin"), "rb").read())

print("=== curve fits (full piecewise spec) ===")
fit_v = fit(Xv, Yv, C.vlog, 1e-5, 1e-2, "V-Log record")
fit_o = fit(Xo, Yo, C.logc3, 1e-5, 1e-1, "ARRI off record")
fit_n = fit(Xn, Yn, C.logc3, 1e-5, 1e-1, "ARRI on record")

# Manual table (S1M2 operating instructions, 0190): full range and video range
manual = {
    "black": dict(full=95, video=145, ire_full=3.5, ire_video=9.2),
    "gray18": dict(full=400, video=407, ire_full=38, ire_video=39),
    "clip_off": dict(full=877, video=817, ire_full=93, ire_video=86),
    "clip_on": dict(full=928, video=861, ire_full=99, ire_video=91),
}
print("\n=== S1M2 manual table vs standard LogC3 formula ===")
for k, v in manual.items():
    if k == "black":
        x = 0.0
    else:
        stops = {"gray18": 0.0, "clip_off": 6.34, "clip_on": 7.00}[k]
        x = 0.18 * 2 ** stops
    full = 1023 * C.logc3(x)
    video = C.full_to_video(full)
    print("%-9s manual full=%4d video=%3d | formula full=%7.2f video=%7.2f" % (k, v["full"], v["video"], full, video))

# exact stops at the manual clip codes
print("\n=== exact exposure stops at clip codes ===")
for k in ("clip_off", "clip_on"):
    full = manual[k]["full"] / 1023.0
    x = float(C.logc3_inv(full))
    stops = np.log2(x / 0.18) if x > 0 else float("nan")
    print("%-9s full=%d  LogC3=%.5f  x=%.4f  stops above 18%%=%+.3f" % (k, manual[k]["full"], full, x, stops))
# V-Log record peak + 128 black
peak_full = Yv.max() + 128.0
xpk = float(C.vlog_inv(peak_full / 1023.0))
print("V-Log record peak Y=%d -> full code %.1f -> x=%.4f -> stops above 18%%=%+.3f"
      % (Yv.max(), peak_full, xpk, np.log2(xpk / 0.18)))

# ---------- code allocation across exposure ----------
K = 219.0 / 255.0
stops = np.linspace(-7, 7, 1401)
e = 2.0 ** stops
x = 0.18 * e


def logc_slope(x):
    d = np.where(x > C.LOGC_CUT, C.LOGC_C * np.log10(2.0) * C.LOGC_A * x / (C.LOGC_A * x + C.LOGC_B),
                 C.LOGC_C * 0 + C.LOGC_E * x * np.log(2.0))
    return 1023.0 * K * d


def vlog_slope(x):
    d = np.where(x >= C.VLOG_CUT, C.VLOG_C * np.log10(2.0) * x / (x + C.VLOG_B),
                 C.VLOG_E * x * np.log(2.0))
    return 1023.0 * K * d


sl_logc = logc_slope(x)
sl_vlog = vlog_slope(x)
ratio = sl_vlog / sl_logc
print("\n=== codes per stop (video range, 10-bit) ===")
print("%6s %8s %8s %8s %8s %8s" % ("stops", "LogC3", "VLog", "ratio", "qLogC3", "qVLog"))
for s in (-6, -4, -2, 0, 2, 4, 6):
    i = int(np.argmin(abs(stops - s)))
    print("%6d %8.2f %8.2f %8.3f %8.4f %8.4f"
          % (s, sl_logc[i], sl_vlog[i], ratio[i], 1 / sl_logc[i], 1 / sl_vlog[i]))
print("ratio VLog/LogC3: min %.3f at %+.2f stops, max %.3f at %+.2f stops"
      % (ratio.min(), stops[np.argmin(ratio)], ratio.max(), stops[np.argmax(ratio)]))
# RMS quantization error in stops over the range where both curves are log (exclude toes)
mask = (x > 0.01) & (stops <= 6.3)
print("RMS 0.5-code error (stops): LogC3 %.5f  VLog %.5f  ratio %.3f"
      % (np.sqrt(np.mean((0.5 / sl_logc[mask]) ** 2)),
         np.sqrt(np.mean((0.5 / sl_vlog[mask]) ** 2)),
         np.sqrt(np.mean((0.5 / sl_vlog[mask]) ** 2)) / np.sqrt(np.mean((0.5 / sl_logc[mask]) ** 2))))

# mapping VLog code -> LogC3 code: local gain
print("\n=== VLog -> LogC3 local gain (dLogC3/dVLog) ===")
for s in (-6, -4, -2, 0, 2, 4, 6):
    i = int(np.argmin(abs(stops - s)))
    print("%+d stop: gain %.3f  (one VLog code -> %.3f LogC3 codes; %s)"
          % (s, sl_logc[i] / sl_vlog[i], sl_logc[i] / sl_vlog[i],
             "VLog finer" if sl_vlog[i] > sl_logc[i] else "LogC3 finer"))

# save
res = dict(fits=dict(vlog=fit_v, arri_off=fit_o, arri_on=fit_n), manual=manual,
           vlog_peak=dict(record=int(Yv.max()), full=float(peak_full), stops=float(np.log2(xpk / 0.18))))
json.dump(res, open(os.path.join(OUT, "stage1_curves.json"), "w"), indent=1)

np.savez(os.path.join(OUT, "stage1_code_alloc.npz"), stops=stops, logc=sl_logc, vlog=sl_vlog,
         logc_codes=C.full_to_video(1023 * C.logc3(x)), vlog_codes=C.full_to_video(1023 * C.vlog(x)))
print("\nwrote stage1_curves.json / stage1_code_alloc.npz")

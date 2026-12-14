# -*- coding: utf-8 -*-
"""Stage 4: post-DCTL round trip vs native; baked Rec.709 tone compression."""
import json, os
import numpy as np
import arri_core as C
from lutlib import ARRI, lut_eval

OUT = r"work\arrigap"
rng = np.random.default_rng(11)

# ---------------- post DCTL round trip ----------------
# random AWG3 linear colours, in gamut
N = 20000
rgb = rng.uniform(0, 1, (N, 3))
# keep reasonably bright / not pure noise
rgb = np.clip(rgb, 0.002, 1.0)
xyz = C.rgb_to_xyz(rgb, C.AWG3)
# convert to V-Gamut (may be out of gamut; keep in-gamut)
vg = C.xyz_to_rgb(xyz, C.VGAMUT)
mask = np.all(vg >= 0, 1) & np.all(vg <= 1, 1)
rgb = rgb[mask]; vg = vg[mask]
print("post round-trip colours in both gamuts:", len(rgb))

def q10_video(c):
    return np.round(C.full_to_video(1023.0 * c)) / 1023.0

def unq10_video(c):
    return C.video_to_full(1023.0 * c) / 1023.0

# native LogC3 10-bit
native_enc = q10_video(C.logc3(rgb))
native_dec = C.logc3_inv(unq10_video(native_enc))
# external: VLog 10-bit -> decode -> VG->AWG3 -> LogC3 float (or 10-bit)
vlog_enc = q10_video(C.vlog(vg))
vlog_dec = C.vlog_inv(unq10_video(vlog_enc))
awg_from_vlog = np.clip(vlog_dec @ C.M_VG_TO_AWG3.T, 0, 1)
ext_float = awg_from_vlog
ext_10 = C.logc3_inv(unq10_video(q10_video(C.logc3(awg_from_vlog))))

def stats(a, b, label):
    d = np.abs(a - b)
    # dE00 via AWG3 -> XYZ
    lab_a = C.xyz_to_lab(C.rgb_to_xyz(np.clip(a, 0, 1), C.AWG3))
    lab_b = C.xyz_to_lab(C.rgb_to_xyz(np.clip(b, 0, 1), C.AWG3))
    de = C.de2000(lab_a, lab_b)
    print("%-34s code max %6.2f mean %6.3f | dE00 mean %.4f p99 %.3f max %.2f"
          % (label, d.max() * 1023, d.mean() * 1023, de.mean(), np.percentile(de, 99), de.max()))
    return dict(code_max=float(d.max() * 1023), code_mean=float(d.mean() * 1023),
                de_mean=float(de.mean()), de_p99=float(np.percentile(de, 99)), de_max=float(de.max()))

print("\n=== 10-bit round-trip errors (vs original linear AWG3) ===")
res = {}
res["native"] = stats(rgb, native_dec, "native LogC3 10-bit")
res["external_float"] = stats(rgb, ext_float, "VLog 10-bit -> AWG3 (float LC3)")
res["external_10bit"] = stats(rgb, ext_10, "VLog 10-bit -> AWG3 -> LC3 10-bit")
res["native_vs_external_float"] = stats(native_dec, ext_float, "native vs external (float)")
res["native_vs_external_10"] = stats(native_dec, ext_10, "native vs external (10-bit)")

# neutral ramp: native vs external in LogC3 code
print("\n=== neutral ramp: native LogC3 code vs external VLog->LogC3 ===")
print("%6s %8s %8s %8s" % ("stops", "native", "external", "diff"))
for s in (-6, -4, -2, 0, 2, 4, 6):
    x = 0.18 * 2 ** s
    nat = 1023 * C.logc3(x)
    vgv = float(C.xyz_to_rgb(C.rgb_to_xyz(np.array([x, x, x]), C.REC709), C.VGAMUT)[0])
    vc = 1023 * C.vlog(vgv)
    back = C.vlog_inv(np.round(C.full_to_video(vc)) / 1023.0)
    # round-trip through 10-bit video: encode/decode consistently
    vc10 = np.round(C.full_to_video(vc)) / 1023.0
    back = C.vlog_inv(C.video_to_full(1023 * vc10) / 1023.0)
    ext = 1023 * C.logc3(back)
    print("%+6d %8.2f %8.2f %+8.2f" % (s, nat, ext, ext - nat))

# ---------------- baked Rec.709 tone compression ----------------
print("\n=== ARRI Film-A LUT: LogC3 -> Rec.709 tone curve ===")
e = np.linspace(-8, 8, 3201)
x = 0.18 * 2 ** e
lc_full = C.logc3(x)
out = lut_eval(ARRI, np.stack([lc_full] * 3, -1))[:, 0]
# find 18% and key stops
def at(v):
    return float(np.interp(v, e, out * 1023))
print("18%% output code: %.1f (log code %.1f)" % (at(0), 1023 * C.logc3(0.18)))
for s in (2, 4, 6, 6.34, 7.0, 8):
    print("+%.2f stops: LUT out %6.1f codes (log %5.1f)" % (s, at(s), C.full_to_video(1023 * C.logc3(0.18 * 2 ** s))))
# codes per stop
d = np.gradient(out * 1023, e)
print("codes/stop at 0/+2/+4/+6: %s" % np.round([np.interp(v, e, d) for v in (0, 2, 4, 6)], 1))
print("output at log white (e=+8.26): %.1f" % at(8.26))
# where does output reach 0.99 / 1.0?
for thr in (0.99, 0.999, 1.0):
    idx = np.argmax(out >= thr)
    print("output reaches %.3f at %+.2f stops (out=%.1f)" % (thr, e[idx], out[idx] * 1023))

# 1D inverse of neutral tone curve: 10-bit baked -> back to log
q = np.round(out * 1023) / 1023.0
inv = np.interp(q, out, e)  # output code -> exposure stops
# compare recovered stops to original stops
err = inv - e
print("baked 10-bit -> inverse tone: stop error mean %.4f max %.4f (over -6..+6)"
      % (np.mean(np.abs(err[(e >= -6) & (e <= 6)])), np.max(np.abs(err[(e >= -6) & (e <= 6)]))))
res["baked"] = dict(out18=at(0), out_plus2=at(2), out_plus4=at(4), out_plus6=at(6),
                    out_clip_off=at(6.34), out_clip_on=at(7.0),
                    codes_per_stop=[float(np.interp(v, e, d)) for v in (0, 2, 4, 6)],
                    inv_stop_err_mean=float(np.mean(np.abs(err[(e >= -6) & (e <= 6)]))))

# ---------------- slot 0 analysis ----------------
print("\n=== recovered 'ARRI 709' slot 0 ===")
import struct
b8 = open(r"work/ptpopcode/menu/B8.bin", "rb").read()
off = 0x1B794
ln, grid, tag = struct.unpack_from("<IHH", b8, off)
slot = np.frombuffer(b8[off + 8:off + 8 + grid ** 3 * 6], dtype="<u2").reshape(grid, grid, grid, 3).astype(float) / 65535
# order [b,g,r]? flat data r fastest -> reshape (b,g,r); transpose to [r,g,b]
slot = np.ascontiguousarray(slot.transpose(2, 1, 0, 3))
neu = np.array([[u, u, u] for u in np.linspace(0, 1, 33)])
so = lut_eval(slot, neu)[:, 0] * 1023
print("input u -> output code:", np.round(so[::4], 1))
print("18%% input (u=0.4) output %.1f, peak %.1f, black %.1f" % (so[13], so.max(), so[0]))

json.dump(res, open(os.path.join(OUT, "stage4_roundtrip.json"), "w"), indent=1)
print("\nwrote stage4_roundtrip.json")

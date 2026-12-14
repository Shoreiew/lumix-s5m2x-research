# -*- coding: utf-8 -*-
"""Stage 5: can a baked .cube produce a real LogC3/AWG3 file on S5M2X?

Reference: scene linear AWG3 -> LogC3 10-bit video code.
External: same scene -> V-Gamut -> V-Log 10-bit video code -> 17^3/33^3 LUT
          (V-Log/V-Gamut -> LogC3/AWG3) -> 10-bit video code.
"""
import json, os
import numpy as np
import arri_core as C
from lutlib import lut_eval

OUT = r"work\arrigap"
rng = np.random.default_rng(23)

# ---------------- build the log-to-log LUT ----------------
def build_loglut(n):
    g = np.linspace(0, 1, n)
    R, G, B = np.meshgrid(g, g, g, indexing="ij")
    u = np.stack([R, G, B], -1)                # V-Log video-range normalised
    full = C.video_to_full(64.0 + 876.0 * u) / 1023.0
    vg = C.vlog_inv(full)
    awg = np.maximum(vg @ C.M_VG_TO_AWG3.T, 0.0)
    lc_full = C.logc3(awg)
    lc_video = (C.full_to_video(1023.0 * lc_full) - 64.0) / 876.0
    return np.clip(lc_video, 0, 1)


# ---------------- test colours ----------------
def vcode_video(rgb_awg):
    xyz = C.rgb_to_xyz(rgb_awg, C.AWG3)
    vg = C.xyz_to_rgb(xyz, C.VGAMUT)
    ok = np.all(vg >= 0, 1)
    vfull = C.vlog(np.maximum(vg, 0))
    u = (C.full_to_video(1023.0 * vfull) - 64.0) / 876.0
    return np.clip(u, 0, 1), ok


def native_video(rgb_awg):
    lfull = C.logc3(np.maximum(rgb_awg, 0))
    return (C.full_to_video(1023.0 * lfull) - 64.0) / 876.0


rgb = []
cat = []
for ev in (0, -2, 2):
    for c in C.MACBETH_LIN:
        rgb.append(np.clip(c * 2 ** ev, 0, 1)); cat.append("macbeth")
for c in [(0.8, 0.55, 0.42), (0.65, 0.45, 0.33), (0.45, 0.30, 0.22), (0.9, 0.75, 0.6),
          (0.55, 0.38, 0.30), (0.35, 0.24, 0.19)]:
    for ev in (0, -2):
        rgb.append(np.clip(np.array(c) * 2 ** ev, 0, 1)); cat.append("skin")
for u in np.linspace(0.05, 0.95, 37):
    rgb.append(np.array([u, u, u])); cat.append("neutral")
n = 0
while n < 3000:
    c = rng.uniform(0, 1, 3)
    mx, mn = c.max(), c.min()
    if mx < 0.15 or (mx - mn) / mx < 0.25:
        continue
    vg = C.xyz_to_rgb(C.rgb_to_xyz(c, C.AWG3), C.VGAMUT)
    if np.all(vg >= 0) and np.all(vg <= 1):
        rgb.append(c); cat.append("saturated"); n += 1
rgb = np.array(rgb); cat = np.array(cat)

u_in, ok = vcode_video(rgb)
rgb = rgb[ok]; cat = cat[ok]; u_in = u_in[ok]
native = native_video(rgb)
print("test colours:", len(rgb), {c: int((cat == c).sum()) for c in set(cat)})


def metrics(o, label, native_sub=None):
    def dec(v):
        full = C.video_to_full(64.0 + 876.0 * np.clip(v, 0, 1)) / 1023.0
        return C.rgb_to_xyz(C.logc3_inv(full), C.AWG3)
    nat = native if native_sub is None else native_sub
    lab_o = C.xyz_to_lab(dec(o)); lab_n = C.xyz_to_lab(dec(nat))
    de = C.de2000(lab_n, lab_o)
    dc = np.abs(o - nat) * 876
    print("%-36s code mean %6.2f p99 %6.2f max %7.2f | dE00 mean %.3f p99 %.2f max %.2f"
          % (label, dc.mean(), np.percentile(dc, 99), dc.max(), de.mean(), np.percentile(de, 99), de.max()))
    return dict(code_mean=float(dc.mean()), code_p99=float(np.percentile(dc, 99)), code_max=float(dc.max()),
                de_mean=float(de.mean()), de_p99=float(np.percentile(de, 99)), de_max=float(de.max()))


res = {}
print("\n=== external log-to-log LUT vs native LogC3 (10-bit video) ===")
for n in (17, 33):
    tab = build_loglut(n)
    o = lut_eval(tab, np.round(u_in * 1023) / 1023)
    o10 = np.round(o * 1023) / 1023
    res[f"N{n}"] = metrics(o10, f"{n}^3 LUT + 10-bit in/out")
    for c in ("macbeth", "skin", "neutral", "saturated"):
        m = cat == c
        res[f"N{n}_{c}"] = metrics(o10[m], f"   {n}^3 {c}", native[m])

# no LUT: VLog just relabelled as LogC3 (worst case)
o = np.clip(u_in, 0, 1)
res["relabel"] = metrics(o, "V-Log relabelled as LogC3 (no LUT)")

# neutral ramp detail
print("\n=== neutral ramp: native LogC3 code vs 17^3 LUT output ===")
tab17 = build_loglut(17)
for s in (-6, -4, -2, 0, 2, 4, 6):
    x = 0.18 * 2 ** s
    awg = np.array([[x, x, x]])
    uu, _ = vcode_video(awg)
    nat = float(native_video(awg)[0, 0]) * 876 + 64
    ext = float(lut_eval(tab17, np.round(uu * 1023) / 1023)[0, 0]) * 876 + 64
    print("%+d stop: native %6.1f  LUT17 %6.1f  diff %+5.2f codes" % (s, nat, ext, ext - nat))

json.dump(res, open(os.path.join(OUT, "stage5_loglut.json"), "w"), indent=1)
print("\nwrote stage5_loglut.json")

# -*- coding: utf-8 -*-
"""Stage 3b: LUT simulation on a realistic, in-gamut test set with category breakdown."""
import json, os
import numpy as np
import arri_core as C
from lutlib import load_cube, lut_eval, reference_from_video, build_combined_lut, ARRI

OUT = r"work\arrigap"


def vcode_from_linear(rgb):
    return C.full_to_video(1023.0 * C.vlog(np.clip(rgb, 0, 1)))


def make_set():
    pts = []
    cat = []
    names = []
    # Macbeth at 3 exposures
    for ev in (0.0, -2.0, 2.0):
        rgb = np.clip(C.MACBETH_LIN * (2.0 ** ev), 0, 1)
        u = vcode_from_linear(rgb)
        u = (u - 64.0) / 876.0
        for i in range(len(u)):
            pts.append(np.clip(u[i], 0, 1)); cat.append("macbeth"); names.append(f"m{i}_{ev:+.0f}")
    # skin tones
    for rgb in [(0.8, 0.55, 0.42), (0.65, 0.45, 0.33), (0.45, 0.30, 0.22), (0.9, 0.75, 0.6),
                (0.55, 0.38, 0.30), (0.35, 0.24, 0.19)]:
        for ev in (0.0, -2.0):
            u = (vcode_from_linear(np.array(rgb) * 2 ** ev) - 64) / 876
            pts.append(np.clip(u, 0, 1)); cat.append("skin"); names.append(f"s_{ev:+.0f}")
    # neutral ramp
    for u in np.linspace(0.05, 0.95, 37):
        pts.append([u, u, u]); cat.append("neutral"); names.append(f"n{u:.2f}")
    # in-both-gamut saturated colours: sample V-Gamut RGB, keep if AWG3 RGB in [0,1]
    rng = np.random.default_rng(7)
    n = 0
    while n < 3000:
        rgb = rng.uniform(0, 1, 3)
        # make it reasonably saturated
        mx = rgb.max(); mn = rgb.min()
        if mx < 0.15 or (mx - mn) / mx < 0.25:
            continue
        xyz = C.rgb_to_xyz(rgb, C.VGAMUT)
        awg = C.xyz_to_rgb(xyz, C.AWG3)
        if np.all(awg >= -1e-3) and np.all(awg <= 1.001):
            u = (vcode_from_linear(rgb) - 64) / 876
            if np.all(u >= 0.02) and np.all(u <= 0.98):
                pts.append(u); cat.append("saturated"); names.append("sat")
                n += 1
    return np.array(pts), np.array(cat), np.array(names)


pts, cat, names = make_set()
ideal = reference_from_video(pts, True, True)
print("test points:", len(pts), {c: int((cat == c).sum()) for c in set(cat)})


def metrics(o, label):
    lab_i = C.xyz_to_lab(C.rgb_to_xyz(np.clip(C.rec709_eotf(o), 0, 1), C.REC709))
    lab_r = C.xyz_to_lab(C.rgb_to_xyz(np.clip(C.rec709_eotf(ideal), 0, 1), C.REC709))
    d = C.de2000(lab_r, lab_i)
    cod = np.abs(o - ideal).max(-1) * 1023
    row = dict(label=label, mean=float(d.mean()), median=float(np.median(d)),
               p95=float(np.percentile(d, 95)), p99=float(np.percentile(d, 99)), max=float(d.max()),
               code_mean=float(cod.mean()), code_p99=float(np.percentile(cod, 99)), code_max=float(cod.max()))
    print("%-34s dE00 mean %5.2f med %5.2f p95 %5.2f p99 %5.2f max %6.2f | code mean %5.1f p99 %5.1f max %6.1f"
          % (label, row["mean"], row["median"], row["p95"], row["p99"], row["max"],
             row["code_mean"], row["code_p99"], row["code_max"]))
    return row


summary = {}
for n in (17, 33):
    tab, _ = build_combined_lut(n, True, True)
    o = lut_eval(tab, np.round(pts * 1023) / 1023)
    o10 = np.round(o * 1023) / 1023
    summary[f"N{n}"] = metrics(o10, f"combined {n}^3 + 10-bit in/out")
    for c in ("macbeth", "skin", "neutral", "saturated"):
        m = cat == c
        lab_i = C.xyz_to_lab(C.rgb_to_xyz(np.clip(C.rec709_eotf(o10[m]), 0, 1), C.REC709))
        lab_r = C.xyz_to_lab(C.rgb_to_xyz(np.clip(C.rec709_eotf(ideal[m]), 0, 1), C.REC709))
        d = C.de2000(lab_r, lab_i)
        print("   %-22s %-6s dE00 mean %5.2f p99 %5.2f max %6.2f"
              % (f"N{n}", c, d.mean(), np.percentile(d, 99), d.max()))
        summary[f"N{n}_{c}"] = dict(mean=float(d.mean()), p99=float(np.percentile(d, 99)), max=float(d.max()))

# no gamut conversion, correct LogC3 encode
o = reference_from_video(pts, False, True)
summary["no_gamut"] = metrics(o, "correct LogC3, no VG->AWG3")
for c in ("macbeth", "skin", "saturated"):
    m = cat == c
    lab_i = C.xyz_to_lab(C.rgb_to_xyz(np.clip(C.rec709_eotf(o[m]), 0, 1), C.REC709))
    lab_r = C.xyz_to_lab(C.rgb_to_xyz(np.clip(C.rec709_eotf(ideal[m]), 0, 1), C.REC709))
    d = C.de2000(lab_r, lab_i)
    print("   no_gamut %-12s dE00 mean %5.2f p99 %5.2f max %6.2f"
          % (c, d.mean(), np.percentile(d, 99), d.max()))

# naive direct LogC3 LUT on V-Log
o = lut_eval(ARRI, np.round(pts * 1023) / 1023)
summary["naive"] = metrics(o, "ARRI LC3 LUT fed directly with V-Log")

# neutral axis detail
print("\n=== neutral axis (combined 33^3) ===")
neu = np.array([[u, u, u] for u in np.linspace(0.02, 0.98, 49)])
id_n = reference_from_video(neu)
tab33, _ = build_combined_lut(33)
o_n = lut_eval(tab33, np.round(neu * 1023) / 1023)
err = (o_n - id_n)[:, 0] * 1023
for u, e, oo, ii in zip(neu[:, 0], err, o_n[:, 0] * 1023, id_n[:, 0] * 1023):
    if abs(u - round(u, 2)) < 1e-9 and (round(u, 2) * 100) % 10 == 0:
        print("  u=%.2f  out %6.1f  ideal %6.1f  err %+6.2f" % (u, oo, ii, e))

json.dump(summary, open(os.path.join(OUT, "stage3b_lut.json"), "w"), indent=1)
print("\nwrote stage3b_lut.json")

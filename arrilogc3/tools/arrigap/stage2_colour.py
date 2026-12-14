# -*- coding: utf-8 -*-
"""Stage 2: colour error of gamma-only vs gamut-converted vs log-domain matrix (CC2-style)."""
import json, os
import numpy as np
import arri_core as C

OUT = r"work\arrigap"

# ---------------- test colours ----------------
# Macbeth under D65 (scene-linear Rec.709 RGB)
mac = C.MACBETH_LIN
names = ["dark skin", "light skin", "blue sky", "foliage", "blue flower", "bluish green",
         "orange", "purplish blue", "moderate red", "purple", "yellow green", "orange yellow",
         "blue", "green", "red", "yellow", "magenta", "cyan", "white", "neutral 8",
         "neutral 6.5", "neutral 5", "neutral 3.5", "black"]

# synthetic: saturated primaries/secondaries and skin-like tones, at several levels
syn = []
syn_names = []
for base, nm in [((1, 0, 0), "R"), ((0, 1, 0), "G"), ((0, 0, 1), "B"),
                 ((1, 1, 0), "Y"), ((0, 1, 1), "C"), ((1, 0, 1), "M")]:
    for lv in (1.0, 0.5, 0.2):
        syn.append(np.array(base, float) * lv)
        syn_names.append(f"{nm}{int(lv*100)}")
for rgb, nm in [((0.8, 0.55, 0.42), "skin1"), ((0.65, 0.45, 0.33), "skin2"),
                ((0.45, 0.30, 0.22), "skin3"), ((0.9, 0.75, 0.6), "skin4")]:
    syn.append(np.array(rgb)); syn_names.append(nm)
syn = np.array(syn)

scene = np.vstack([mac, syn])
scene_names = names + syn_names
# scene is Rec.709 linear RGB -> XYZ
xyz_ref = C.rgb_to_xyz(scene, C.REC709)
lab_ref = C.xyz_to_lab(xyz_ref)


def to_gamut(xyz, prim):
    rgb = C.xyz_to_rgb(xyz, prim)
    return np.clip(rgb, 0.0, 1.0), rgb


def encode_decode(rgb_lin, enc=C.logc3, dec=C.logc3_inv, quant=None):
    y = enc(np.clip(rgb_lin, 0.0, 1.0))
    if quant is not None:
        y = np.round(y * quant) / quant
    return dec(y)


def report(name, xyz):
    lab = C.xyz_to_lab(xyz)
    d76 = C.de76(lab_ref, lab)
    d00 = C.de2000(lab_ref, lab)
    # exclude neutrals for colour-only stats? keep all + a saturated subset
    sat = np.array([n in ("R100", "G100", "B100", "Y100", "C100", "M100") for n in scene_names])
    print("%-28s dE76 mean %6.2f max %7.2f | dE00 mean %6.2f max %7.2f | saturated dE00 max %7.2f"
          % (name, d76.mean(), d76.max(), d00.mean(), d00.max(), d00[sat].max() if sat.any() else np.nan))
    return dict(dE76_mean=float(d76.mean()), dE76_max=float(d76.max()),
                dE00_mean=float(d00.mean()), dE00_max=float(d00.max()),
                dE00_sat_max=float(d00[sat].max()) if sat.any() else None,
                per_patch=[dict(name=n, dE76=float(a), dE00=float(b)) for n, a, b in zip(scene_names, d76, d00)])


results = {}
print("=== colour paths (no 10-bit quantisation) ===")
# A: native AWG3 (reference)
rgb_awg, raw = to_gamut(xyz_ref, C.AWG3)
rgb_awg = encode_decode(rgb_awg)
results["A_native_AWG3"] = report("A native AWG3", C.rgb_to_xyz(rgb_awg, C.AWG3))

# B: gamma only, V-Gamut interpreted as AWG3
rgb_vg, raw_vg = to_gamut(xyz_ref, C.VGAMUT)
rgb_b = encode_decode(rgb_vg)
results["B_gamma_only_VG_as_AWG3"] = report("B gamma-only (VG as AWG3)", C.rgb_to_xyz(rgb_b, C.AWG3))

# C: exact V-Gamut -> AWG3 in linear light
rgb_c = encode_decode(np.clip(rgb_vg @ C.M_VG_TO_AWG3.T, 0, 1))
results["C_exact_VG_to_AWG3"] = report("C VG->AWG3 linear", C.rgb_to_xyz(rgb_c, C.AWG3))

# D: matrix applied to LogC3-encoded values (CC2-style, float)
enc_vg = C.logc3(np.clip(rgb_vg, 0, 1))
enc_d = np.clip(enc_vg @ C.M_VG_TO_AWG3.T, 0, 1)
rgb_d = C.logc3_inv(enc_d)
results["D_matrix_in_log_domain"] = report("D VG->AWG3 in log domain", C.rgb_to_xyz(rgb_d, C.AWG3))

# D2: matrix in log domain but best-fit 3x3 (least squares on encoded pairs)
X = C.logc3(np.clip(rgb_vg, 0, 1))
Y = C.logc3(np.clip(rgb_vg @ C.M_VG_TO_AWG3.T, 0, 1))
Mfit, *_ = np.linalg.lstsq(X, Y, rcond=None)
enc_d2 = np.clip(X @ Mfit, 0, 1)
rgb_d2 = C.logc3_inv(enc_d2)
results["D2_bestfit_log_matrix"] = report("D2 best-fit log matrix", C.rgb_to_xyz(rgb_d2, C.AWG3))

# E: CC2 integer s16/512 in log domain + 10-bit quantisation
Mq = np.round(C.M_VG_TO_AWG3 * 512.0) / 512.0
enc_e = np.clip(np.round(X @ Mq.T * 1023.0) / 1023.0, 0, 1)
rgb_e = C.logc3_inv(enc_e)
results["E_CC2_s16_10bit"] = report("E CC2 s16/512 + 10-bit", C.rgb_to_xyz(rgb_e, C.AWG3))

# F: matrix quantised only (linear domain, 512 step)
rgb_f = C.logc3_inv(C.logc3(np.clip(np.clip(rgb_vg @ Mq.T, 0, 1), 0, 1)))
results["F_matrix_quant_only"] = report("F matrix quant only", C.rgb_to_xyz(rgb_f, C.AWG3))

print("\n=== matrix values ===")
print("VG->AWG3 (float):\n", np.round(C.M_VG_TO_AWG3, 6))
print("VG->AWG3 *512 rounded:\n", np.round(C.M_VG_TO_AWG3 * 512))
print("coefficient error (float-units): max %.2e" % np.max(np.abs(Mq - C.M_VG_TO_AWG3)))
print("best-fit log-domain matrix:\n", np.round(Mfit, 4))
print("row sums float:", np.round(C.M_VG_TO_AWG3.sum(1), 6), " quant:", np.round(Mq.sum(1), 6))

# 10-bit quantisation of the native AWG3 vs converted path
print("\n=== 10-bit quantisation only (no LUT) ===")
for nm, rgb in (("native AWG3", rgbAwg := rgb_awg), ("VG->AWG3", rgb_c)):
    q = np.round(C.logc3(np.clip(rgb, 0, 1)) * 1023) / 1023
    lab = C.xyz_to_lab(C.rgb_to_xyz(C.logc3_inv(q), C.AWG3))
    print("%-12s dE00 mean %.3f max %.3f" % (nm, C.de2000(lab_ref, lab).mean(), C.de2000(lab_ref, lab).max()))

json.dump(results, open(os.path.join(OUT, "stage2_colour.json"), "w"), indent=1)
print("\nwrote stage2_colour.json")

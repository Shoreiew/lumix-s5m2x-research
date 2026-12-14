# -*- coding: utf-8 -*-
"""Exact native-record S5M2X V-Log -> S1M2 ARRI LogC3 products.

The two ends are driven by the actual 49-knot records found in the firmware:

  S5M2X V-Log video record : work/compress_pr_app.bin  @ 0x1D130B0 (rec 117)
  S1M2 ARRI DR-off record  : .../S1M2/_views/app.bin   @ 0x1EAE510  (rec 89)
  S1M2 ARRI DR-on  record  : .../S1M2/_views/app.bin   @ 0x1EAE440  (rec 88)

Record format: 12-byte header, X[49] u16 @ +0x0C, Y[49] u16 @ +0x6E.
Y is the black-subtracted curve:  Y = 1023*LogC3(X*s) - black.
The downstream black is added back: V-Log 128, LogC3 95.

DR Boost changes the linear-input gain, not the LogC3 shape:
  s_vlog = 9.20234e-4, s_arri_off = 9.19810e-4, s_arri_on = 1.45582e-3.
At x_norm = 0.18 both ARRI records sit at full code 400 (video 407).

Colour: V-Gamut -> AWG3, linear-domain 3x3, D65, row sums 1.
The standard colorimetric matrix is used; S1M2's exact in-camera
implementation (TDL/CC2) is not statically located (see report 176).
"""
import hashlib
import json
import os
import struct

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
S5_APP = os.path.join(ROOT, "work", "compress_pr_app.bin")
S1_APP = os.path.join(ROOT, "work", "s1m2e_base", "decrypted", "S1M2",
                      "_views", "app.bin")
OUT = os.path.join(ROOT, "work", "arrigap", "native")

VLOG_OFF = 0x1D130B0
ARRI_OFF_OFF = 0x1EAE510
ARRI_OFF_ON = 0x1EAE440

# Y = 1023*f(X*s) - black   (fitted scales from report 176)
S_VLOG = 9.20234e-4
S_ARRI_OFF = 9.19810e-4
S_ARRI_ON = 1.45582e-3

VLOG_BLACK = 128.0
ARRI_BLACK = 95.0

# ARRI video-range spec anchors: black 145, 18% 407, clip 817 / 861
ARRI_VIDEO_BLACK = 145.0
ARRI_VIDEO_CLIP_OFF = 817.0
ARRI_VIDEO_CLIP_ON = 861.0
ARRI_FULL_CLIP_OFF = 877.0
ARRI_FULL_CLIP_ON = 928.0

# V-Gamut -> AWG3 (D65, row sums 1)
M_VG_AWG3 = np.array([
    [1.092002, -0.100674, 0.008672],
    [-0.072659, 0.983774, 0.088885],
    [-0.014945, 0.053426, 0.961520],
], float)


def read_record(path, off):
    b = open(path, "rb").read()
    rec = b[off:off + 0xD0]
    if len(rec) != 0xD0:
        raise ValueError("short record at %s:%#x" % (path, off))
    X = np.array(struct.unpack_from("<49H", rec, 0x0C), float)
    Y = np.array(struct.unpack_from("<49H", rec, 0x0C + 98), float)
    return X, Y, hashlib.sha256(rec).hexdigest()


VX, VY, VHASH = read_record(S5_APP, VLOG_OFF)
AX_OFF, AY_OFF, AHASH_OFF = read_record(S1_APP, ARRI_OFF_OFF)
AX_ON, AY_ON, AHASH_ON = read_record(S1_APP, ARRI_OFF_ON)


def logc3(x):
    """ARRI LogC3 EI800 encoding, 0..1 in / 0..1 out (SUP 3.x constants)."""
    x = np.asarray(x, float)
    cut = 0.010591
    a, b, c, d, e, f = 5.555556, 0.052272, 0.247190, 0.385537, 5.367655, 0.092809
    return np.where(x > cut, c * np.log10(a * x + b) + d, e * x + f)


def vlog_internal_to_linear(y):
    """V-Log record output (0..771) -> normalised scene linear."""
    xv = np.interp(np.clip(y, VY[0], VY[-1]), VY, VX)
    return xv * S_VLOG


def arri_linear_to_full(lin, dr_on=False):
    """Normalised scene linear -> ARRI 10-bit full-range code."""
    X, Y = (AX_ON, AY_ON) if dr_on else (AX_OFF, AY_OFF)
    s = S_ARRI_ON if dr_on else S_ARRI_OFF
    xa = np.clip(np.asarray(lin, float) / s, X[0], X[-1])
    return np.interp(xa, X, Y) + ARRI_BLACK


def chain(u, input_video=False, gamut=True, dr_on=False):
    """u: 0..1 normalised input code. Returns 0..1 full-range output code.

    input_video : u is legal-range normalised (0..1 = code 64..940);
                  otherwise full-range (0..1 = code 0..1023).
    The output is always full-range normalised (full_code/1023), which is
    the canonical .cube convention; a legal-range host re-encodes it.
    """
    u = np.asarray(u, float)
    full_in = (64.0 + 876.0 * u) if input_video else (1023.0 * u)
    internal = np.clip(full_in - VLOG_BLACK, 0.0, VY[-1])
    lin = vlog_internal_to_linear(internal)
    if gamut:
        lin = np.maximum(lin @ M_VG_AWG3.T, 0.0)
    full_out = arri_linear_to_full(lin, dr_on=dr_on)
    return np.clip(full_out / 1023.0, 0.0, 1.0)


def build_lut(n, input_video=False, gamut=True, dr_on=False):
    g = np.linspace(0.0, 1.0, n)
    R, G, B = np.meshgrid(g, g, g, indexing="ij")
    u = np.stack([R, G, B], axis=-1)
    return chain(u, input_video=input_video, gamut=gamut, dr_on=dr_on)


def write_cube(path, tab, title, note):
    n = tab.shape[0]
    with open(path, "w", newline="\n", encoding="ascii") as f:
        f.write("# %s\n" % title)
        f.write("# %s\n" % note)
        f.write("# generated from the native 49-knot records, 2026-12-10\n")
        f.write('TITLE "S5M2X VLog to S1M2 ARRI LogC3"\n')
        f.write("LUT_3D_SIZE %d\n" % n)
        f.write("DOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n")
        for b in range(n):
            for g in range(n):
                for r in range(n):
                    v = tab[r, g, b]
                    f.write("%.7f %.7f %.7f\n" % (v[0], v[1], v[2]))


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def curve_csv(path, X, Y, s):
    with open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write("index,x14,x_norm,internal_y,full_code,video_code,formula_full,residual\n")
        for i in range(49):
            full = Y[i] + ARRI_BLACK
            video = ARRI_VIDEO_BLACK + (full - ARRI_BLACK) * (
                (ARRI_VIDEO_CLIP_OFF if s == S_ARRI_OFF else ARRI_VIDEO_CLIP_ON)
                - ARRI_VIDEO_BLACK) / (
                (ARRI_FULL_CLIP_OFF if s == S_ARRI_OFF else ARRI_FULL_CLIP_ON)
                - ARRI_BLACK)
            formula = 1023.0 * float(logc3(X[i] * s))
            f.write("%d,%.0f,%.9f,%.0f,%.1f,%.1f,%.3f,%.3f\n" % (
                i, X[i], X[i] * s, Y[i], full, video, formula, full - formula))


def anchor_rows():
    rows = []
    # Native ARRI records: black, 18%, clip
    for name, X, Y, s, full_clip in [
        ("arri_off", AX_OFF, AY_OFF, S_ARRI_OFF, ARRI_FULL_CLIP_OFF),
        ("arri_on", AX_ON, AY_ON, S_ARRI_ON, ARRI_FULL_CLIP_ON),
    ]:
        for point, xnorm in [("black", 0.0), ("18% gray", 0.18),
                             ("clip", X[-1] * s)]:
            full = float(np.interp(xnorm / s, X, Y) + ARRI_BLACK)
            rows.append(dict(record=name, point=point,
                             x14=round(float(xnorm / s), 1),
                             x_norm=round(xnorm, 6),
                             full_code=round(full, 2),
                             formula_full=round(1023.0 * float(logc3(xnorm)), 2)))
    # V-Log -> ARRI mapping at the three input anchors
    for name, dr_on in [("vlog_to_arri_off", False), ("vlog_to_arri_on", True)]:
        for point, code in [("black", 128.0), ("18% gray", 433.0), ("clip", 899.0)]:
            u = np.array([[[code / 1023.0] * 3]])
            full = float(chain(u, gamut=True, dr_on=dr_on)[0, 0, 0] * 1023.0)
            rows.append(dict(record=name, point=point, vlog_full=code,
                             full_code=round(full, 2)))
    return rows


def main():
    os.makedirs(OUT, exist_ok=True)
    products = []

    jobs = [
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_33.cube", 33, False, False),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_video_33.cube", 33, True, False),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_17.cube", 17, False, False),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_video_17.cube", 17, True, False),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon_full_33.cube", 33, False, True),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon_video_33.cube", 33, True, True),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon_full_17.cube", 17, False, True),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_65.cube", 65, False, False),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon_full_65.cube", 65, False, True),
    ]
    for name, n, iv, on in jobs:
        tab = build_lut(n, input_video=iv, gamut=True, dr_on=on)
        path = os.path.join(OUT, name)
        note = ("input %s; output full 0-1023; V-Gamut -> AWG3; %s"
                % ("legal 64-940" if iv else "full 0-1023",
                   "DR Boost ON record" if on else "DR Boost OFF record"))
        write_cube(path, tab, "S5M2X V-Log -> S1M2 native ARRI LogC3", note)
        products.append(dict(file=name, grid=n, input="video" if iv else "full",
                             output="full",
                             dr_boost="on" if on else "off",
                             sha256=sha(path), bytes=os.path.getsize(path)))

    # no-gamut variant for the colour-error demonstration
    tab = build_lut(33, gamut=False, dr_on=False)
    path = os.path.join(OUT, "S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_full_33_nogamut.cube")
    write_cube(path, tab, "S5M2X V-Log -> ARRI LogC3 curve only (no gamut conversion)",
               "input full range; output full range; V-Gamut kept (deliberately wrong)")
    products.append(dict(file=os.path.basename(path), grid=33, input="full",
                         output="full", dr_boost="off", gamut="none",
                         sha256=sha(path), bytes=os.path.getsize(path)))

    curve_csv(os.path.join(OUT, "arri_logc3_dr_off_49.csv"),
              AX_OFF, AY_OFF, S_ARRI_OFF)
    curve_csv(os.path.join(OUT, "arri_logc3_dr_on_49.csv"),
              AX_ON, AY_ON, S_ARRI_ON)

    with open(os.path.join(OUT, "vlog_record_49.csv"), "w",
              newline="\n", encoding="utf-8") as f:
        f.write("index,x14,internal_y,full_code\n")
        for i in range(49):
            f.write("%d,%.0f,%.0f,%.0f\n" % (i, VX[i], VY[i], VY[i] + VLOG_BLACK))

    anchors = anchor_rows()
    with open(os.path.join(OUT, "native_anchors.csv"), "w",
              newline="\n", encoding="utf-8") as f:
        keys = ["record", "point", "x14", "x_norm", "internal_y", "full_code",
                "video_code", "formula_full", "vlog_full"]
        f.write(",".join(keys) + "\n")
        for r in anchors:
            f.write(",".join("" if r.get(k) is None else str(r[k]) for k in keys) + "\n")

    manifest = dict(
        generated="2026-12-10",
        source=dict(
            vlog=dict(file="work/compress_pr_app.bin", offset=hex(VLOG_OFF),
                      size=0xD0, sha256=VHASH),
            arri_off=dict(file="work/s1m2e_base/decrypted/S1M2/_views/app.bin",
                          offset=hex(ARRI_OFF_OFF), size=0xD0, sha256=AHASH_OFF),
            arri_on=dict(file="work/s1m2e_base/decrypted/S1M2/_views/app.bin",
                         offset=hex(ARRI_OFF_ON), size=0xD0, sha256=AHASH_ON),
        ),
        scales=dict(vlog=S_VLOG, arri_off=S_ARRI_OFF, arri_on=S_ARRI_ON),
        black=dict(vlog_full=VLOG_BLACK, arri_full=ARRI_BLACK,
                   arri_video=ARRI_VIDEO_BLACK),
        clips=dict(full_off=ARRI_FULL_CLIP_OFF, full_on=ARRI_FULL_CLIP_ON,
                   video_off=ARRI_VIDEO_CLIP_OFF, video_on=ARRI_VIDEO_CLIP_ON),
        gamut=dict(src="V-Gamut", dst="AWG3", matrix=M_VG_AWG3.tolist(),
                   note="standard colorimetric matrix; S1M2 in-camera TDL/CC2 not statically located"),
        anchors=anchors,
        products=products,
    )
    with open(os.path.join(OUT, "native_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    print(json.dumps(manifest, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

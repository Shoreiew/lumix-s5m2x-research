# -*- coding: utf-8 -*-
"""LUT parsing/evaluation and the reference V-Log -> ARRI 709 chain."""
import os
import numpy as np
import arri_core as C

OUT = os.path.dirname(os.path.abspath(__file__))
CUBE = os.path.join(OUT, "arri_look", "ARRI Look Library LogC3 to Rec709 3D-LUTs", "3110-Film-A.cube")


def load_cube(path, n=33):
    txt = open(path, encoding="utf-8", errors="ignore").read()
    lines = txt.splitlines()
    start = None
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s or s[0] in "#TtLlDd":
            continue
        pp = s.split()
        if len(pp) == 3:
            try:
                [float(x) for x in pp]
                start = i
                break
            except ValueError:
                pass
    a = np.fromstring(" ".join(lines[start:]), sep=" ").reshape(n, n, n, 3)
    return np.ascontiguousarray(a.transpose(2, 1, 0, 3))


def lut_eval(tab, rgb):
    rgb = np.clip(np.asarray(rgb, float), 0.0, 1.0)
    n = tab.shape[0]
    x = rgb * (n - 1)
    i0 = np.floor(x).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    f = x - i0
    out = np.zeros(rgb.shape[:-1] + (3,))
    for dr in (0, 1):
        wr = f[..., 0] if dr else 1 - f[..., 0]
        for dg in (0, 1):
            wg = f[..., 1] if dg else 1 - f[..., 1]
            for db in (0, 1):
                wb = f[..., 2] if db else 1 - f[..., 2]
                ir = i1[..., 0] if dr else i0[..., 0]
                ig = i1[..., 1] if dg else i0[..., 1]
                ib = i1[..., 2] if db else i0[..., 2]
                out += (wr * wg * wb)[..., None] * tab[ir, ig, ib]
    return out


ARRI = load_cube(CUBE, 33)


def video_to_full_norm(u):
    """u = 0..1 over 64..940 -> full-range code / 1023 (manual-consistent 219/255 mapping)."""
    return C.video_to_full(64.0 + 876.0 * np.asarray(u, float)) / 1023.0


def full_to_video_norm(c):
    return (1023.0 * np.asarray(c, float) - 64.0) / 876.0


def reference_from_video(u, gamut_convert=True, encode_logc=True):
    cf = video_to_full_norm(u)
    x = C.vlog_inv(cf)
    rgb = x if x.ndim > 1 else np.array([x, x, x])
    if gamut_convert:
        rgb = np.maximum(rgb @ C.M_VG_TO_AWG3.T, 0.0)
    if encode_logc:
        lc = C.logc3(rgb)
    else:
        lc = np.clip(rgb, 0.0, 1.0)
    return lut_eval(ARRI, lc)


def build_combined_lut(n, gamut_convert=True, encode_logc=True):
    g = np.linspace(0.0, 1.0, n)
    R, G, B = np.meshgrid(g, g, g, indexing="ij")
    u = np.stack([R, G, B], -1)
    return reference_from_video(u, gamut_convert, encode_logc), n

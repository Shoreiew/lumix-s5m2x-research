# -*- coding: utf-8 -*-
"""Generate exact (49-knot) S5M2X V-Log -> S1M2 ARRI LogC3 DCTLs.

Unlike the analytic DCTL, this one evaluates the actual 49-knot records
from the firmware with piecewise-linear interpolation, so the highlight
knee and the DR Boost scale are reproduced exactly.
"""
import os

import numpy as np

import native_records as N

OUT = N.OUT


def interp_fn(name, X, Y):
    """Generate a C function with an explicit 49-segment if-chain."""
    lines = ["__DEVICE__ float %s(float x)" % name, "{"]
    lines.append("    if (x <= %.6ff) return %.6ff;" % (X[0], Y[0]))
    for i in range(1, 49):
        x0, x1 = float(X[i - 1]), float(X[i])
        y0, y1 = float(Y[i - 1]), float(Y[i])
        slope = 0.0 if x1 == x0 else (y1 - y0) / (x1 - x0)
        lines.append("    if (x <= %.6ff) return %.6ff + (x - %.6ff) * %.9ff;"
                     % (x1, y0, x0, slope))
    lines.append("    return %.6ff;" % float(Y[-1]))
    lines.append("}")
    return "\n".join(lines)


VLOG_FN = interp_fn("interp_vlog", N.VY, N.VX)


def make(name, dr_on):
    X = N.AX_ON if dr_on else N.AX_OFF
    Y = N.AY_ON if dr_on else N.AY_OFF
    s = N.S_ARRI_ON if dr_on else N.S_ARRI_OFF
    clip = 928.0 if dr_on else 877.0
    vclip = 861.0 if dr_on else 817.0
    arri_fn = interp_fn("interp_arri", X, Y)
    text = r"""// {name}
// S5M2X V-Log / V-Gamut -> S1M2 native ARRI LogC3 / AWG3
// Exact 49-knot firmware records, piecewise-linear, 2026-12-10.
//
// Curve source:
//   V-Log record  : work/compress_pr_app.bin @ 0x1D130B0 (rec 117)
//   ARRI record   : S1M2 app.bin @ {arri_off} ({mode})
//   Y = 1023*LogC3(X*s) - 95; add 95 back for the full-range file code.
//   Native clip: {clip} / 1023 full range ({vclip} video).
//
// Input : 0..1 is code/1023 (full range 0..1023). Set INPUT_VIDEO_RANGE 1
//         when the host feeds legal range as 0..1 = code 64..940.
// Output: 0..1 is code/1023 full range. Leave OUTPUT_VIDEO_RANGE 0 for normal
//         hosts; set 1 only if the host expects legal code divided by 1023.
// GAMUT 1 applies the standard V-Gamut -> AWG3 linear 3x3 (row sums 1).
// GAMUT 0 is the deliberately-wrong gamma-only path.

#define INPUT_VIDEO_RANGE  0
#define OUTPUT_VIDEO_RANGE 0
#define GAMUT              1

#define VLOG_BLACK   128.0f
#define ARRI_BLACK    95.0f
#define CLIP         {clip}.0f
#define S_VLOG       {s_vlog}f
#define S_ARRI       {s_arri}f

{vlog_fn}

{arri_fn}

__DEVICE__ float3 transform(int p_Width, int p_Height, int p_X, int p_Y,
                            float p_R, float p_G, float p_B)
{{
    float ir = p_R * 1023.0f, ig = p_G * 1023.0f, ib = p_B * 1023.0f;
#if INPUT_VIDEO_RANGE
    ir = 64.0f + 876.0f * p_R;
    ig = 64.0f + 876.0f * p_G;
    ib = 64.0f + 876.0f * p_B;
#endif
    ir = _fmaxf(_fminf(ir - VLOG_BLACK, 771.0f), 0.0f);
    ig = _fmaxf(_fminf(ig - VLOG_BLACK, 771.0f), 0.0f);
    ib = _fmaxf(_fminf(ib - VLOG_BLACK, 771.0f), 0.0f);
    float vr = interp_vlog(ir) * S_VLOG;
    float vg = interp_vlog(ig) * S_VLOG;
    float vb = interp_vlog(ib) * S_VLOG;
#if GAMUT
    float ar =  1.092002f * vr - 0.100674f * vg + 0.008672f * vb;
    float ag = -0.072659f * vr + 0.983774f * vg + 0.088885f * vb;
    float ab = -0.014945f * vr + 0.053426f * vg + 0.961520f * vb;
    ar = _fmaxf(ar, 0.0f); ag = _fmaxf(ag, 0.0f); ab = _fmaxf(ab, 0.0f);
#else
    float ar = vr, ag = vg, ab = vb;
#endif
    float fr = _fminf(interp_arri(ar / S_ARRI) + ARRI_BLACK, CLIP);
    float fg = _fminf(interp_arri(ag / S_ARRI) + ARRI_BLACK, CLIP);
    float fb = _fminf(interp_arri(ab / S_ARRI) + ARRI_BLACK, CLIP);
#if OUTPUT_VIDEO_RANGE
    fr = (64.0f + 876.0f * fr / 1023.0f);
    fg = (64.0f + 876.0f * fg / 1023.0f);
    fb = (64.0f + 876.0f * fb / 1023.0f);
#endif
    return make_float3(fr / 1023.0f, fg / 1023.0f, fb / 1023.0f);
}}
""".format(
        name=name,
        arri_off=("0x1EAE440" if dr_on else "0x1EAE510"),
        mode=("DR Boost ON" if dr_on else "DR Boost OFF"),
        clip=int(clip), vclip=int(vclip),
        s_vlog=N.S_VLOG, s_arri=s,
        vlog_fn=VLOG_FN, arri_fn=arri_fn,
    )
    path = os.path.join(OUT, name)
    with open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write(text)
    print("wrote", path, os.path.getsize(path), "bytes")


def main():
    make("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff_exact.dctl", False)
    make("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon_exact.dctl", True)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""Generate exact S5M2X V-Log -> S1M2 ARRI LogC3 DCTLs.

The native S1M2 ARRI records are standard LogC3 EI800:
    full = 1023 * LogC3(L)   (L = normalised scene linear, 0.18 = 18% grey)
with a hard native clip at 877 (DR Boost off) or 928 (DR Boost on).
DR Boost changes the highlight headroom, not the curve shape.
"""
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "work", "arrigap", "native")

TEMPLATE = r"""// {name}
// S5M2X V-Log / V-Gamut  ->  S1M2 native ARRI LogC3 / AWG3
// Generated from the native 49-knot records, 2026-12-10.
//
// Native curve = standard ARRI LogC3 EI800 (same formula as ARRI SUP 3.x)
// plus the native S1M2 clip: {clip} / 1023 full range.
// The two S1M2 records (DR off / DR on) fit the same LogC3 formula;
// DR Boost changes the linear-input gain/headroom, not the curve shape.
//
// Input : 0..1 is code/1023 (full range 0..1023). Set INPUT_VIDEO_RANGE 1
//         when the host feeds legal range as 0..1 = code 64..940.
// Output: 0..1 is code/1023 full range. Leave OUTPUT_VIDEO_RANGE 0 for normal
//         hosts; set 1 only if the host expects legal code divided by 1023.
// GAMUT 1 applies the standard V-Gamut -> AWG3 linear 3x3 (row sums 1).
// GAMUT 0 is the deliberately-wrong gamma-only path.
//
// Anchors (full range): black 95, 18% grey 400, clip {clip}.
// Video range (nominal ARRI): black 145, 18% grey 407, clip {vclip}.

#define INPUT_VIDEO_RANGE  0
#define OUTPUT_VIDEO_RANGE 0
#define GAMUT              1
#define ARRI_CLIP          {clip_norm}f

__DEVICE__ float vlog_decode(float y)
{{
    if (y >= 0.181f) return _powf(10.0f, (y - 0.598206f) / 0.241514f) - 0.00873f;
    return (y - 0.125f) / 5.6f;
}}

__DEVICE__ float logc3_encode(float x)
{{
    if (x > 0.010591f) return 0.247190f * _log10f(5.555556f * x + 0.052272f) + 0.385537f;
    return 5.367655f * x + 0.092809f;
}}

__DEVICE__ float3 transform(int p_Width, int p_Height, int p_X, int p_Y,
                            float p_R, float p_G, float p_B)
{{
    float r = p_R, g = p_G, b = p_B;
#if INPUT_VIDEO_RANGE
    r = (64.0f + 876.0f * r) / 1023.0f;
    g = (64.0f + 876.0f * g) / 1023.0f;
    b = (64.0f + 876.0f * b) / 1023.0f;
#endif
    float vr = vlog_decode(r), vg = vlog_decode(g), vb = vlog_decode(b);
#if GAMUT
    float ar =  1.092002f * vr - 0.100674f * vg + 0.008672f * vb;
    float ag = -0.072659f * vr + 0.983774f * vg + 0.088885f * vb;
    float ab = -0.014945f * vr + 0.053426f * vg + 0.961520f * vb;
    ar = _fmaxf(ar, 0.0f); ag = _fmaxf(ag, 0.0f); ab = _fmaxf(ab, 0.0f);
#else
    float ar = vr, ag = vg, ab = vb;
#endif
    float lr = logc3_encode(ar);
    float lg = logc3_encode(ag);
    float lb = logc3_encode(ab);
    lr = _fminf(lr, ARRI_CLIP);
    lg = _fminf(lg, ARRI_CLIP);
    lb = _fminf(lb, ARRI_CLIP);
#if OUTPUT_VIDEO_RANGE
    lr = (64.0f + 876.0f * lr) / 1023.0f;
    lg = (64.0f + 876.0f * lg) / 1023.0f;
    lb = (64.0f + 876.0f * lb) / 1023.0f;
#endif
    return make_float3(lr, lg, lb);
}}
"""


def main():
    os.makedirs(OUT, exist_ok=True)
    jobs = [
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRoff.dctl", 877.0, 817.0),
        ("S5M2X_VLog_to_S1M2_ARRI_LogC3_DRon.dctl", 928.0, 861.0),
    ]
    for name, clip, vclip in jobs:
        text = TEMPLATE.format(name=name, clip=int(clip), vclip=int(vclip),
                               clip_norm=clip / 1023.0)
        path = os.path.join(OUT, name)
        with open(path, "w", newline="\n", encoding="utf-8") as f:
            f.write(text)
        print("wrote", path, os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main()

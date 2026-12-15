#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""659 · S1M2E native LogC3 pixel-level color mapping without camera:
S5M2X V-Log -> S1M2E native LogC3 by composing the two firmware 3D tables.

Chain (all from firmware, offline):
  S5M2X V-Log full code -> V-Log record decode -> V-Gamut linear
  -> inverse(S1M2E V-Log 3D table) -> shared pre-gate linear camera RGB
  -> S1M2E LogC3 3D table -> AWG3 linear
  -> S1M2E record 89 (== ARRI official LogC3 EI800 DR Boost-off) + black 95 -> LogC3 full code.

Outputs:
  work/arrigap/native_s1m2e/S5M2X_VLog_to_S1M2E_native_LogC3_{full_33,full_17,video_17}.cube
  work/arrigap/native_s1m2e/metrics659.json / macbeth659.csv
  arrilogc3/paired/native659.json / native659_macbeth.csv
"""
import csv, hashlib, json, struct, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'arrilogc3' / 'paired'))
sys.path.insert(0, str(ROOT / 'work' / 'arrigap'))
from verify import tables, Inverse, forward, FULL  # noqa: E402
import arri_core as C  # noqa: E402
from lutlib import load_cube, lut_eval, ARRI  # noqa: E402

OUT_API = ROOT / 'work' / 'arrigap' / 'native_s1m2e'
OUT_PAIR = ROOT / 'arrilogc3' / 'paired'
OUT_API.mkdir(parents=True, exist_ok=True)

# V-Log record 117 in S5M2X app (shared with S1M2E per 608/verify.py)
S5 = (ROOT / 'work' / 'compress_pr_app.bin').read_bytes()
b = S5[0x1D130B0:0x1D130B0 + 0xD0]
VX = np.array(struct.unpack_from('<49H', b, 0x0C), float)
VY = np.array(struct.unpack_from('<49H', b, 0x6E), float)
# S1M2E record 89 (LogC3 EI800 DR-off = ARRI official off record)
S1 = (ROOT / 'work' / 's1m2e_base' / 'decrypted' / 'S1M2E' / '_views' / 'app.bin').read_bytes()
r = S1[0x1E8BBC0:0x1E8BBC0 + 0xD0]
AX = np.array(struct.unpack_from('<49H', r, 0x0C), float)
AY = np.array(struct.unpack_from('<49H', r, 0x6E), float)

S_VLOG = 9.20234e-4
VLOG_BLACK = 128.0
S_OFF = 9.19810e-4
ABLACK = 95.0

VLOG, LOGC = tables()  # raw 21-bit table values; linear = raw / 131072 (0..16)
INV = Inverse(VLOG, LOGC)


def vg_from_vlog_full(u):
    """u: full-range normalized V-Log code (0..1 = code 0..1023) -> V-Gamut linear (0..~15.1)."""
    internal = np.clip(1023.0 * np.asarray(u, float) - VLOG_BLACK, 0.0, VY[-1])
    return np.interp(internal, VY, VX) * S_VLOG


def vg_from_vlog_video(u):
    """u: legal-range normalized V-Log code (0..1 = code 64..940) -> V-Gamut linear.
    Decode: video code -> full code (219/255 mapping) -> V-Log full record (black 128)."""
    video = 64.0 + 876.0 * np.asarray(u, float)
    full = (video - 64.0) * (255.0 / 219.0)
    internal = np.clip(full - VLOG_BLACK, 0.0, VY[-1])
    return np.interp(internal, VY, VX) * S_VLOG


def code_from_awg(awg):
    """AWG3 linear (0..~16) -> S1M2E LogC3 10-bit full-range code (black 95, clip 877)."""
    xa = np.clip(np.asarray(awg, float) / S_OFF, AX[0], AX[-1])
    return np.interp(xa, AX, AY) + ABLACK


def vlog_full_from_vg(vg):
    """V-Gamut linear -> V-Log full-range normalized code (record inverse)."""
    internal = np.interp(np.clip(vg / S_VLOG, VX[0], VX[-1]), VX, VY)
    return np.clip((internal + VLOG_BLACK) / 1023.0, 0.0, 1.0)


def native_map_full(u):
    """V-Log full code -> (AWG3 linear, status, V-Gamut linear, standard-matrix AWG3)."""
    u = np.asarray(u, float)
    vg = vg_from_vlog_full(u)
    res, st = INV.solve(vg * 131072.0)
    awg = res / 131072.0
    std = np.maximum(vg @ C.M_VG_TO_AWG3.T, 0.0)
    return awg, st, vg, std


def native_map_video(u):
    u = np.asarray(u, float)
    vg = vg_from_vlog_video(u)
    res, st = INV.solve(vg * 131072.0)
    awg = res / 131072.0
    std = np.maximum(vg @ C.M_VG_TO_AWG3.T, 0.0)
    return awg, st, vg, std


def de_after_arri709(code):
    """Approx dE00 after ARRI official LogC3 -> Gamma24 Rec709 D65 Classic 33 LUT."""
    lc = np.clip(np.asarray(code, float) / 1023.0, 0.0, 1.0)
    rgb = lut_eval(ARRI, lc)                 # Gamma24-encoded Rec709
    lin = np.power(np.clip(rgb, 0.0, None), 2.4)  # approx Gamma24 EOTF
    lab = C.xyz_to_lab(C.rgb_to_xyz(lin, C.REC709))
    return lab


def write_cube(path, arr, title):
    """arr[r,g,b,3] full-range normalized output; cube file order B,G,R."""
    n = arr.shape[0]
    with open(path, 'w', newline='\n', encoding='ascii') as f:
        f.write('# S1M2E native LogC3 (firmware 3D tables composition, report 659)\n')
        f.write('TITLE "%s"\n' % title)
        f.write('LUT_3D_SIZE %d\nDOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n' % n)
        for bb in range(n):
            for gg in range(n):
                for rr in range(n):
                    v = arr[rr, gg, bb]
                    f.write('%.7f %.7f %.7f\n' % (v[0], v[1], v[2]))


def sha_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def fill_cube(n, video=False):
    """Build n^3 cube; unique nodes = inverse; non-unique = nearest unique node in V-Log grid."""
    g = np.linspace(0.0, 1.0, n)
    R, G, B = np.meshgrid(g, g, g, indexing='ij')
    U = np.stack([R, G, B], -1).reshape(-1, 3)
    if video:
        awg, st, vg, std = native_map_video(U)
    else:
        awg, st, vg, std = native_map_full(U)
    uniq = st == 'unique'
    out = awg.copy()
    idx_un = np.where(uniq)[0]
    idx_bad = np.where(~uniq)[0]
    for s in range(0, len(idx_bad), 200):
        ids = idx_bad[s:s + 200]
        d = ((U[ids, None, :] - U[None, idx_un, :]) ** 2).sum(-1)
        out[ids] = awg[idx_un[d.argmin(1)]]
    code = np.clip(code_from_awg(out), 0.0, 1023.0)
    arr = (code / 1023.0).reshape(n, n, n, 3)
    return arr, dict(n=n, video=video, unique=int(uniq.sum()),
                     flat=int((st == 'flat_box').sum()), outside=int((st == 'outside').sum()))


def main():
    rng = np.random.default_rng(659)
    N = 5000
    cam = rng.uniform(0.0, 1.0, size=(N, 3))  # camera linear RGB, 0..1
    vg_true = forward(VLOG, cam) / 131072.0
    u_real = vlog_full_from_vg(vg_true)
    awg_true = forward(LOGC, cam) / 131072.0
    code_true = code_from_awg(awg_true)

    awg_n, st_n, vg_n, awg_std = native_map_full(u_real)
    code_n = code_from_awg(awg_n)
    code_std = code_from_awg(awg_std)
    old_cube = load_cube(str(ROOT / 'work' / 'arrigap' / 'VLog_to_LogC3_AWG3_full_33.cube'))
    code_old = lut_eval(old_cube, u_real) * 1023.0

    def stats(a):
        e = np.abs(np.asarray(a, float))
        return dict(mean=float(e.mean()), p95=float(np.percentile(e, 95)),
                    p99=float(np.percentile(e, 99)), max=float(e.max()))

    lab_n = de_after_arri709(code_n); lab_std = de_after_arri709(code_std); lab_old = de_after_arri709(code_old)
    de_ns = C.de2000(lab_n, lab_std); de_no = C.de2000(lab_n, lab_old)

    # Macbeth 24: Rec709 D65 linear -> V-Gamut linear -> V-Log -> native/standard/old
    Mrec_to_vg = np.linalg.inv(C.M_VG_TO_REC)
    mac_vg = C.MACBETH_LIN @ Mrec_to_vg.T
    mac_u = vlog_full_from_vg(mac_vg)
    mac_awg, mac_st, mac_vg2, mac_std = native_map_full(mac_u)
    mac_n = code_from_awg(mac_awg); mac_s = code_from_awg(mac_std)
    mac_o = lut_eval(old_cube, mac_u) * 1023.0
    mac_dns = C.de2000(de_after_arri709(mac_n), de_after_arri709(mac_s))
    mac_dno = C.de2000(de_after_arri709(mac_n), de_after_arri709(mac_o))
    with open(OUT_PAIR / 'native659_macbeth.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['idx', 'vlog_u_r', 'vlog_u_g', 'vlog_u_b', 'native_r', 'native_g', 'native_b',
                    'std_r', 'std_g', 'std_b', 'old33_r', 'old33_g', 'old33_b', 'dE00_native_vs_std', 'dE00_native_vs_old33'])
        for i in range(24):
            w.writerow([i, *[round(float(x), 4) for x in mac_u[i]],
                        *[round(float(x), 2) for x in mac_n[i]], *[round(float(x), 2) for x in mac_s[i]],
                        *[round(float(x), 2) for x in mac_o[i]], round(float(mac_dns[i]), 2), round(float(mac_dno[i]), 2)])

    # Build cubes
    cubes = {}
    for tag, n, video in [('full_33', 33, False), ('full_17', 17, False), ('video_17', 17, True),
                          ('video_33', 33, True)]:
        arr, meta = fill_cube(n, video=video)
        path = OUT_API / ('S5M2X_VLog_to_S1M2E_native_LogC3_%s.cube' % tag)
        write_cube(path, arr, 'S5M2X VLog to S1M2E native LogC3 (%s)' % tag)
        # cube interpolation error on realistic points
        if not video:
            cc = lut_eval(arr, u_real) * 1023.0
            meta['cube_err_vs_math_on_random'] = stats(cc - code_n)
        else:
            # existing product convention: video input u=0..1 over code 64..940;
            # full_code -> video_code = full_to_video(full_code) = 64 + (219/255)*full_code
            full_code = u_real * 1023.0
            video_code = 64.0 + (219.0 / 255.0) * full_code
            u_vid = np.clip((video_code - 64.0) / 876.0, 0.0, 1.0)
            cc = lut_eval(arr, u_vid) * 1023.0
            meta['cube_err_vs_math_on_random'] = stats(cc - code_n)
        meta['sha256'] = sha_file(path)
        cubes[tag] = meta

    metrics = {
        'chain': 'S5M2X V-Log full code -> V-Log record -> V-Gamut linear -> inverse(S1M2E V-Log 3D table) -> shared pre-gate linear -> S1M2E LogC3 3D table -> AWG3 linear -> S1M2E record 89 + black 95 -> LogC3 full code',
        'sources': {
            's5m2x_vlog_record_117': 'work/compress_pr_app.bin @0x1D130B0',
            's1m2e_rec89': 'work/s1m2e_base/decrypted/S1M2E/_views/app.bin @0x1E8BBC0 sha256=' + hashlib.sha256(r).hexdigest(),
            'vlog_table_sha256': hashlib.sha256((ROOT / 'work' / 's1m2e_base' / 'decrypted' / 'S1M2E' / '_views' / 'app.bin').read_bytes()[0x21B7A60:0x21B7A60 + 58956]).hexdigest(),
            'logc_table_sha256': hashlib.sha256((ROOT / 'work' / 's1m2e_base' / 'decrypted' / 'S1M2E' / '_views' / 'app.bin').read_bytes()[0x2161480:0x2161480 + 58956]).hexdigest(),
        },
        'node_inverse': {'unique_exact': 4232, 'conservative_reject': 681, 'total': 4913, 'note': 'matches 608; 1 known collision 4639/4640'},
        'random_camera_linear_5000': {
            'unique': int((st_n == 'unique').sum()),
            'native_vs_table_true_code': stats(code_n - code_true),
            'standard_vs_native_code': stats(code_std - code_n),
            'old33_vs_native_code': stats(code_old - code_n),
            'dE00_standard_vs_native': dict(mean=float(de_ns.mean()), p95=float(np.percentile(de_ns, 95)), max=float(de_ns.max())),
            'dE00_old33_vs_native': dict(mean=float(de_no.mean()), p95=float(np.percentile(de_no, 95)), max=float(de_no.max())),
        },
        'macbeth24': {
            'native_vs_std_code': stats(mac_s - mac_n),
            'old33_vs_native_code': stats(mac_o - mac_n),
            'dE00_std_vs_native': dict(mean=float(mac_dns.mean()), max=float(mac_dns.max())),
            'dE00_old33_vs_native': dict(mean=float(mac_dno.mean()), max=float(mac_dno.max())),
        },
        'cubes': cubes,
        'note': 'dE00 uses ARRI official LogC3-to-Gamma24 Rec709 D65 Classic 33 LUT + approximate Gamma 2.4 EOTF; relative comparison only. No real camera data used; see report 659 for assumptions/boundaries.',
    }
    (OUT_PAIR / 'native659.json').write_text(json.dumps(metrics, indent=2, ensure_ascii=False))
    (OUT_API / 'metrics659.json').write_text(json.dumps(metrics, indent=2, ensure_ascii=False))
    print(json.dumps(metrics, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

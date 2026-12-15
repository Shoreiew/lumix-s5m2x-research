#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""658 · S1M2E native LogC3 pixel-level reference baseline + real-capture manifest compare.

Offline only. Reads firmware/ARRI official reference records/tables; never touches camera.
Usage:
  python pixel658.py                 # run reference baseline, write pixel658.json / CSVs
  python pixel658.py --manifest f.csv  # compare a capture manifest (10-bit RGB codes)
Manifest CSV columns: patch,ref_r,ref_g,ref_b,pred_r,pred_g,pred_b
  ref_*  = measured native S1M2E LogC3 10-bit codes (full range)
  pred_* = our model prediction for the same input patches
"""
import argparse, csv, hashlib, json, struct, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
S1_APP = ROOT / 'work/s1m2e_base/decrypted/S1M2E/_views/app.bin'
ARR_OFF = ROOT / 'work/arrilog/arrilog-extract/LogC3-EI800-DR-Boost-off.bin'
ARR_ON = ROOT / 'work/arrilog/arrilog-extract/LogC3-EI800-DR-Boost-on.bin'
OUT = Path(__file__).resolve().parent

sys.path.insert(0, str(ROOT / 'work/arrigap'))
from arri_core import logc3  # noqa: E402
from verify import tables, FULL  # noqa: E402

# Standard V-Gamut -> AWG3 (D65, row sums 1), from work/arrigap/native_records.py / report 176
M_VG_AWG3 = np.array([[1.092002, -0.100674, 0.008672],
                      [-0.072659, 0.983774, 0.088885],
                      [-0.014945, 0.053426, 0.961520]], float)
S_OFF = 9.19810e-4   # ARRI LogC3 EI800 DR-off input scale (report 176 / native_records.py)
S_ON = 1.45582e-3    # ARRI LogC3 EI800 DR-on input scale
BLACK = 95.0


def parse_record(path, off=0):
    b = Path(path).read_bytes()[off:off + 0xD0]
    if len(b) != 0xD0:
        raise ValueError(f'short record {path}')
    X = np.array(struct.unpack_from('<49H', b, 0x0C), float)
    Y = np.array(struct.unpack_from("<49H", b, 0x6E), float)
    return X, Y, b


def sha(b):
    return hashlib.sha256(b).hexdigest()


def full_to_video(c):
    return 64.0 + (219.0 / 255.0) * np.asarray(c, float)


def fit_scale(X, Y):
    """Fit input scale s minimizing RMS of 1023*LogC3(X*s) vs record full code (Y+95)."""
    best = None
    for s in np.linspace(1e-5, 5e-3, 5000):
        d = 1023.0 * logc3(X * s) - (Y + BLACK)
        rms = float(np.sqrt((d * d).mean()))
        if best is None or rms < best['rms']:
            best = dict(scale=float(s), rms=rms, mean=float(d.mean()),
                        min=float(d.min()), max=float(d.max()))
    return best


def baseline():
    s89X, s89Y, s89 = parse_record(S1_APP, 0x1E8BBC0)
    s88X, s88Y, s88 = parse_record(S1_APP, 0x1E8BAF0)
    aoffX, aoffY, aoff = parse_record(ARR_OFF)
    aonX, aonY, aon = parse_record(ARR_ON)
    r = {
        'sha256': {
            's1m2e_rec89': sha(s89), 's1m2e_rec88': sha(s88),
            'arri_off': sha(aoff), 'arri_on': sha(aon)},
        'bytes_equal': {
            's1m2e_rec89_vs_arri_off': s89 == aoff,
            's1m2e_rec88_vs_rec89': s88 == s89,
            'arri_off_vs_arri_on': aoff == aon},
        'max_y': {'s1m2e_rec89': float(s89Y.max()), 's1m2e_rec88': float(s88Y.max()),
                  'arri_off': float(aoffY.max()), 'arri_on': float(aonY.max())},
    }
    # 49-knot and dense differences (record89 vs ARRI official off)
    if s89 == aoff:
        r['knot_diff_rec89_vs_arri_off'] = dict(mean=0.0, max=0.0)
    else:
        d = s89Y - aoffY
        r['knot_diff_rec89_vs_arri_off'] = dict(mean=float(d.mean()), max=float(np.abs(d).max()))
    # ARRI formula vs record
    r['formula_fit'] = {
        's1m2e_rec89': fit_scale(s89X, s89Y),
        'arri_off': fit_scale(aoffX, aoffY),
        'arri_on': fit_scale(aonX, aonY),
    }
    # anchors from rec89 (full code = Y + 95); linear = X * S_OFF for S1M2E DR-off
    def fullcode(lin):
        return float(np.interp(lin / S_OFF, s89X, s89Y) + BLACK)
    anchors = {}
    for nm, lin in [('black', 0.0), ('18pct', 0.18), ('white1.0', 1.0),
                    ('clip_x16383', 16383 * S_OFF)]:
        c = fullcode(lin)
        anchors[nm] = dict(linear=lin, x=lin / S_OFF, full=c, video=float(full_to_video(c)))
    r['anchors_rec89'] = anchors
    # gray knots CSV
    with open(OUT / 'pixel658_gray.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['knot', 'X', 's1m2e_rec89_Y', 's1m2e_full_code', 's1m2e_video_code',
                    'arri_off_Y', 'arri_off_full_code', 'diff_full_code'])
        for i in range(49):
            c = s89Y[i] + BLACK
            w.writerow([i, int(s89X[i]), int(s89Y[i]), round(c, 3), round(float(full_to_video(c)), 3),
                        int(aoffY[i]), round(aoffY[i] + BLACK, 3), round(c - (aoffY[i] + BLACK), 6)])
    # 3D LUT baseline
    vlog, logc = tables()
    eq = int((vlog == logc).all(1).sum())
    pred = vlog @ M_VG_AWG3.T
    diff = pred - logc
    def logc_code(lin):
        return np.clip(np.interp(np.clip(lin, 0, 1) * 16383.0, s89X, s89Y) + BLACK, 0, 1023)
    code_diff = logc_code(pred / FULL) - logc_code(logc / FULL)
    r['lut_baseline'] = {
        'nodes': int(len(vlog)),
        'equal_nodes_vlog_vs_logc': eq,
        'different_nodes': int(len(vlog) - eq),
        'standard_vg_awg3_residual_linear': {
            'mean_abs': float(np.abs(diff).mean() / FULL),
            'max_abs': float(np.abs(diff).max() / FULL)},
        'standard_vg_awg3_residual_code': {
            'mean_abs': float(np.abs(code_diff).mean()),
            'p99_abs': float(np.percentile(np.abs(code_diff), 99)),
            'max_abs': float(np.abs(code_diff).max())},
        'note': 'pred = VLog_table @ M_VG_AWG3.T compared with LogC3_table; the native LogC3 table is a dedicated mapping, not the standard gamut matrix applied to the V-Log table.'}
    # worst nodes CSV (after removing nodes where pred out of range)
    idx = np.argsort(-np.abs(diff).max(1))[:32]
    with open(OUT / 'pixel658_lut_worst.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['node_file_index', 'vlog_r', 'vlog_g', 'vlog_b', 'logc_r', 'logc_g', 'logc_b',
                    'stdpred_r', 'stdpred_g', 'stdpred_b', 'max_abs_code_diff'])
        for i in idx:
            w.writerow([int(i), *[round(float(v) / FULL, 6) for v in vlog[i]],
                        *[round(float(v) / FULL, 6) for v in logc[i]],
                        *[round(float(v) / FULL, 6) for v in pred[i]],
                        round(float(abs(code_diff[i]).max()), 2)])
    return r


def compare_manifest(path):
    rows = []
    with open(path, newline='') as f:
        for row in csv.DictReader(f):
            ref = np.array([float(row[k]) for k in ('ref_r', 'ref_g', 'ref_b')])
            pred = np.array([float(row[k]) for k in ('pred_r', 'pred_g', 'pred_b')])
            d = pred - ref
            rows.append(dict(patch=row.get('patch', ''), d_r=d[0], d_g=d[1], d_b=d[2],
                             max_abs=float(np.abs(d).max()), mean_abs=float(np.abs(d).mean())))
    if not rows:
        raise SystemExit('empty manifest')
    allmax = np.array([r['max_abs'] for r in rows])
    allmean = np.array([r['mean_abs'] for r in rows])
    bias = np.array([[r['d_r'], r['d_g'], r['d_b']] for r in rows]).mean(0)
    summary = dict(patches=len(rows), max_abs_max=float(allmax.max()),
                   max_abs_mean=float(allmax.mean()), mean_abs_mean=float(allmean.mean()),
                   mean_abs_max=float(allmean.max()), channel_bias=[float(x) for x in bias])
    out = OUT / 'pixel658_manifest_report.json'
    out.write_text(json.dumps(dict(summary=summary, patches=rows), indent=2, ensure_ascii=False))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print('written', out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', help='CSV: patch,ref_r,ref_g,ref_b,pred_r,pred_g,pred_b')
    a = ap.parse_args()
    if a.manifest:
        compare_manifest(a.manifest)
        return
    r = baseline()
    (OUT / 'pixel658.json').write_text(json.dumps(r, indent=2, ensure_ascii=False))
    print(json.dumps(r, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

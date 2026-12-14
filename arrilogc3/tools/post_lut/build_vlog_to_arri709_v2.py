#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V-Log (V-Gamut) -> ARRI 709 Classic (K1S1) display look.

纯离线、零风险。串接链路：
  V-Log code -> V-Log 解码 -> 线性 V-Gamut
             -> V-Gamut->AWG3 (CAT16 标准 3x3)
             -> LogC3 EI800 编码
             -> ARRI 官方 K1S1 LUT (LogC3/AWG3 -> Rec709 Gamma2.4)
             -> Rec709 display code

所有传递函数与色域参数来自 colour-science 0.4.7（权威实现）。
输出 .cube 可直接挂达芬奇/任意支持 .cube 的软件。
"""
import os, sys, warnings
warnings.filterwarnings('ignore')
import numpy as np
import colour
from colour.models import (
    log_decoding_VLog, log_encoding_ARRILogC3,
    RGB_COLOURSPACE_V_GAMUT, RGB_COLOURSPACE_ARRI_WIDE_GAMUT_3,
)

ROOT = '<workspace>'
K1S1 = os.path.join(ROOT, 'work/arrilog/official/ARRI_LogC3_v1-2-1_LUT_Package/LUTs/'
                            'ARRI_LogC3-to-Gamma24_Rec709_D65-Classic_33.cube')
OUT  = os.path.join(ROOT, 'work/arrilog/post_lut')

# ---- 1. 权威 V-Gamut -> AWG3 矩阵（CAT16, D65）----
M = colour.matrix_RGB_to_RGB(
    RGB_COLOURSPACE_V_GAMUT, RGB_COLOURSPACE_ARRI_WIDE_GAMUT_3,
    chromatic_adaptation_transform='CAT16')
# RGB 行向量约定: out = in @ M.T
print('=== V-Gamut -> AWG3 (CAT16) ===')
print(np.array2string(M, precision=6, sign='+'))

# ---- 2. 读 K1S1 LUT (33^3) ----
def read_cube(path):
    size = None; data = []
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            if s.upper().startswith('LUT_3D_SIZE'):
                size = int(s.split()[-1]); continue
            if s.upper().startswith(('TITLE','DOMAIN_','LUT_1D')):
                continue
            data.append([float(x) for x in s.split()])
    arr = np.asarray(data, dtype=np.float64)
    assert size and arr.shape[0] == size**3, (size, arr.shape)
    # cube 顺序: r 变化最快。reshape 后 T[ib,ig,ir] = rgb at (r=ir,g=ig,b=ib)
    T = arr.reshape(size, size, size, 3)
    return size, T

N, K1 = read_cube(K1S1)
print(f'K1S1 loaded: {N}^3 = {N**3} entries')

def apply_cube(rgb, T, n):
    """3D trilinear 插值。rgb: (...,3) in [0,1]."""
    rgb = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    r, g, b = rgb[...,0], rgb[...,1], rgb[...,2]
    fr, fg, fb = r*(n-1), g*(n-1), b*(n-1)
    r0 = np.floor(fr).astype(int); g0 = np.floor(fg).astype(int); b0 = np.floor(fb).astype(int)
    r1 = np.minimum(r0+1, n-1); g1 = np.minimum(g0+1, n-1); b1 = np.minimum(b0+1, n-1)
    wr = (fr-r0)[...,None]; wg = (fg-g0)[...,None]; wb = (fb-b0)[...,None]
    def C(bb,gg,rr): return T[bb,gg,rr]
    c000=C(b0,g0,r0); c001=C(b0,g0,r1); c010=C(b0,g1,r0); c011=C(b0,g1,r1)
    c100=C(b1,g0,r0); c101=C(b1,g0,r1); c110=C(b1,g1,r0); c111=C(b1,g1,r1)
    c00 = c000*(1-wr)+c001*wr; c01 = c010*(1-wr)+c011*wr
    c10 = c100*(1-wr)+c101*wr; c11 = c110*(1-wr)+c111*wr
    c0 = c00*(1-wg)+c01*wg; c1 = c10*(1-wg)+c11*wg
    return c0*(1-wb)+c1*wb

# ---- 3. 核心链路 ----
def vlog_to_arri709(vlog_rgb):
    vlog_rgb = np.clip(np.asarray(vlog_rgb, dtype=np.float64), 0.0, 1.0)
    lin_v = log_decoding_VLog(vlog_rgb)           # -> 线性 V-Gamut 反射率
    # v2 修复：高光不裁到 1.0。V-Log 高光线性值可达 ~46，LogC3 编码域完全容纳，
    # 旧版 clip(0,1) 把 >1 的高光全压平（V0.7+ 卡死在 0.739），此处只夹下限。
    lin_a = np.maximum(lin_v @ M.T, 0.0)          # -> 线性 AWG3 (高光保留)
    logc3 = log_encoding_ARRILogC3(lin_a)         # -> LogC3 EI800 code
    return apply_cube(logc3, K1, N), logc3        # -> Rec709 display code

# ---- 4. 自检：关键点 ----
print('\n=== 链路自检 ===')
tests = {
    'black  (V0.125)': [0.125, 0.125, 0.125],
    '18% gray (V0.4233)': [0.423311448760136]*3,
    'mid-up  (V0.55)': [0.55]*3,
    'near-clip (V0.90)': [0.90]*3,
}
for name, v in tests.items():
    out, lc = vlog_to_arri709(v)
    print(f'  {name:22s} V={v[0]:.4f} -> LogC3={lc[0]:.4f} -> Rec709={np.round(out,4)}')

# ---- 5. 生成 .cube (full range 输入) ----
def write_cube(path, size, fn, title):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'TITLE "{title}"\n')
        f.write(f'LUT_3D_SIZE {size}\n')
        f.write('DOMAIN_MIN 0.0 0.0 0.0\n')
        f.write('DOMAIN_MAX 1.0 1.0 1.0\n')
        # cube 顺序: b 外层, g 中, r 内层（r 变化最快）
        coords = np.array([[r/(size-1), g/(size-1), b/(size-1)]
                           for b in range(size) for g in range(size) for r in range(size)])
        out, _ = fn(coords)
        out = np.clip(out, 0.0, 1.0)
        for v in out:
            f.write(f'{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n')
    return path

p33 = write_cube(os.path.join(OUT, 'VLog_to_ARRI709_Classic_v2_full_33.cube'),
                 33, vlog_to_arri709, 'V-Log/V-Gamut -> ARRI 709 Classic (K1S1) v2 full-highlight')
print(f'\nwritten: {p33}  ({os.path.getsize(p33)} B)')

# 65^3 精细版
p65 = write_cube(os.path.join(OUT, 'VLog_to_ARRI709_Classic_v2_full_65.cube'),
                 65, vlog_to_arri709, 'V-Log/V-Gamut -> ARRI 709 Classic (K1S1) v2 full-highlight')
print(f'written: {p65}  ({os.path.getsize(p65)} B)')

print('\nDONE')

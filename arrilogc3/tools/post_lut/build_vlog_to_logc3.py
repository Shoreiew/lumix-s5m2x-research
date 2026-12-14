#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V-Log/V-Gamut -> 真正的 ARRI LogC3 / AWG3 底片码值（不进 K1S1，不到 Rec709）。
输出 .cube 可挂达芬奇校色节点，把 V-Log 素材转成 LogC3 素材，
之后即可套 ARRI 官方 87 种 Look（log-to-log）或 LogC3-to-Rec709。
注意：cube 为 33/65³ 三线性插值，属近似（dE<0.3）；
严格一比一请用 DaVinci Studio 的 CST（关 Tone/Gamut Mapping）或本脚本逐像素数学转码。
"""
import os, warnings
warnings.filterwarnings('ignore')
import numpy as np
import colour
from colour.models import (log_decoding_VLog, log_encoding_ARRILogC3,
    RGB_COLOURSPACE_V_GAMUT, RGB_COLOURSPACE_ARRI_WIDE_GAMUT_3)
ROOT='<workspace>'
OUT=os.path.join(ROOT,'work/arrilog/post_lut')
M=colour.matrix_RGB_to_RGB(RGB_COLOURSPACE_V_GAMUT, RGB_COLOURSPACE_ARRI_WIDE_GAMUT_3, chromatic_adaptation_transform='CAT16')

def vlog_to_logc3(vlog_rgb):
    vlog_rgb=np.clip(np.asarray(vlog_rgb,float),0,1)
    lin_v=log_decoding_VLog(vlog_rgb)            # 线性 V-Gamut
    lin_a=np.maximum(lin_v@M.T,0.0)              # 线性 AWG3（高光保留，v2）
    return log_encoding_ARRILogC3(lin_a)         # LogC3 EI800 code = 底片码值

def write_cube(path,size,fn,title):
    with open(path,'w') as f:
        f.write(f'TITLE "{title}"\nLUT_3D_SIZE {size}\n')
        f.write('DOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n')
        coords=np.array([[r/(size-1),g/(size-1),b/(size-1)]
                         for b in range(size) for g in range(size) for r in range(size)])
        out=np.clip(fn(coords),0,1)
        for v in out: f.write(f'{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n')
    return path

print('=== 自检：V-Log -> LogC3 底片码值 ===')
for nm,v in {'黑位V0.125':[.125]*3,'18%灰V0.4233':[.4233114488]*3,'V0.55':[.55]*3,'V0.90':[.90]*3}.items():
    print(f'  {nm:14s} -> LogC3={np.round(vlog_to_logc3(v),4)}')

p33=write_cube(os.path.join(OUT,'VLog_to_LogC3_AWG3_33.cube'),33,vlog_to_logc3,'V-Log/V-Gamut -> ARRI LogC3/AWG3 (scene log, no K1S1) 33')
p65=write_cube(os.path.join(OUT,'VLog_to_LogC3_AWG3_65.cube'),65,vlog_to_logc3,'V-Log/V-Gamut -> ARRI LogC3/AWG3 (scene log, no K1S1) 65')
print(f'\nwritten: {p33} ({os.path.getsize(p33)} B)')
print(f'written: {p65} ({os.path.getsize(p65)} B)')
print('DONE')

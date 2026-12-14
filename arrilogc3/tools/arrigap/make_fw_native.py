#!/usr/bin/env python3
"""生成固件原生 ARRI 化的数据工件:
1) 9 条替换 gamma 记录 (V-Log 槽 109-117) — 变体 A(ped95, 需黑位补丁) / 变体 B(ped128 自带, toe 截断)
2) TDL 17³ 合成表: new = M(V-Gamut→AWG3) · old(V-Log g7 表)
3) 清单与 SHA256
输入: work/compress_pr_app.bin (S5M2X V2.7 app), S1M2 app (ARRI 原生记录)
输出: work/arrigap/fw_native/
"""
from pathlib import Path
import struct, hashlib, math, json
import numpy as np

ROOT = Path("<workspace>")
S5 = ROOT / "work/compress_pr_app.bin"
S1 = ROOT / "work/s1m2e_base/decrypted/S1M2/_views/app.bin"
OUT = ROOT / "work/arrigap/fw_native"
OUT.mkdir(parents=True, exist_ok=True)

s5 = S5.read_bytes()
s1 = S1.read_bytes()
R0 = 0x1D0D1A0          # S5M2X 记录数组首条 file offset
SLOTS = list(range(109, 118))   # V-Log 9 份副本
ARRI_OFF = 0x1EAE510            # S1M2 ARRI still DR-off (rec89)

def sha(b):
    return hashlib.sha256(b).hexdigest()

# ---------- 1) gamma 记录 ----------
arri = s1[ARRI_OFF:ARRI_OFF + 0xD0]
arri_hdr = arri[:0x0C]
arri_X = list(struct.unpack_from("<49H", arri, 0x0C))
arri_Y = list(struct.unpack_from("<49H", arri, 0x6E))
assert arri_Y[0] == 0 and arri_Y[-1] == 782, arri_Y[:3]

out = {}
for slot in SLOTS:
    off = R0 + slot * 0xD0
    orig = s5[off:off + 0xD0]
    hdr = orig[:0x0C]                      # 保留本槽原头 12B
    # 变体 A: 原生 S1M2 记录 (Y = 1023*LogC3 - 95), 需要把管线 pedestal 从 128 改 95
    a = hdr + bytes(arri[0x0C:0xD0])
    # 变体 B: pedestal-128 归一 (Y = Y_A - 33, 截 0), 不改 pedestal 也得到正确 LogC3 码值
    yB = [max(0, y - 33) for y in arri_Y]
    b = hdr + struct.pack("<49H", *arri_X) + struct.pack("<49H", *yB)
    out.setdefault("A", {})[slot] = a
    out.setdefault("B", {})[slot] = b

dA = OUT / "gamma_records_variantA_ped95"
dB = OUT / "gamma_records_variantB_ped128"
dA.mkdir(exist_ok=True); dB.mkdir(exist_ok=True)
for slot in SLOTS:
    (dA / ("rec%03d_arrilogc3_dr_off.bin" % slot)).write_bytes(out["A"][slot])
    (dB / ("rec%03d_arrilogc3_ped128.bin" % slot)).write_bytes(out["B"][slot])

# ---------- 2) TDL 合成表 ----------
TDL_G7 = 0x1F30520      # V-Log TDL 表体 (id7) file offset, 3 平面 x 0x4CC4
FS = 1 << 21
M = np.array([
    [1.092002, -0.100674, 0.008672],
    [-0.072659, 0.983774, 0.088885],
    [-0.014945, 0.053426, 0.961520],
])
# 平面顺序: p2=R_out, p1=G_out, p0=B_out;  轴: a0=R_in, a1=G_in, a2=B_in
# 合成: new = M · old (按 RGB 通道), 再映射回平面顺序
old = np.stack([
    np.frombuffer(s5, dtype="<u4", count=4913, offset=TDL_G7 + p * 0x4CC4).astype(np.float64)
    for p in range(3)
])  # old[p] = 平面 p
# old[0]=B, old[1]=G, old[2]=R  (按轴响应)
oldB, oldG, oldR = old[0], old[1], old[2]
newR = M[0, 0] * oldR + M[0, 1] * oldG + M[0, 2] * oldB
newG = M[1, 0] * oldR + M[1, 1] * oldG + M[1, 2] * oldB
newB = M[2, 0] * oldR + M[2, 1] * oldG + M[2, 2] * oldB
new = np.clip(np.rint(np.stack([newB, newG, newR])), 0, FS - 1).astype("<u4")
tdl_blob = new.tobytes()
(OUT / "tdl_vlog_slot7_replaced_awg3.bin").write_bytes(tdl_blob)

# 中性轴自检: old 表沿轴的响应 → new 表应等于 M·old
def ax(p, a, k):
    idx = [0, 0, 0]; idx[a] = k
    return int(old[p][(idx[2] * 17 + idx[1]) * 17 + idx[0]])
print("selfcheck axis responses (old → new)/FS:")
for a in range(3):
    k = 16
    oR, oG, oB = ax(2, a, k) / FS, ax(1, a, k) / FS, ax(0, a, k) / FS
    nR, nG, nB = (new[2][( [0,0,0][0] if False else 0)] if False else 0), 0, 0
    idx = [0, 0, 0]; idx[a] = k; n = (idx[2] * 17 + idx[1]) * 17 + idx[0]
    print("  axis%d in=1.0: old(R,G,B)=%s new(R,G,B)=%s" % (
        a, ("%.4f" % oR, "%.4f" % oG, "%.4f" % oB),
        tuple("%.4f" % (int(new[p][n]) / FS) for p in (2, 1, 0))))

# ---------- 3) manifest ----------
man = {"generator": "make_fw_native.py", "S5M2X_app": sha(s5)[:16],
       "S1M2_app": sha(s1)[:16], "ARRI_source_rec_file": hex(ARRI_OFF),
       "TDL_g7_file": hex(TDL_G7), "M": M.tolist(),
       "slots": SLOTS,
       "variantA": "Y = S1M2 native (1023*LogC3-95); requires pipeline pedestal 128->95",
       "variantB": "Y = Y_A - 33 (clamp 0); pedestal untouched; file=1023*LogC3 exact above x=0.006 (-4.9EV), toe clamped below",
       "files": {}}
for p in sorted(OUT.rglob("*.bin")):
    man["files"][str(p.relative_to(OUT))] = sha(p.read_bytes())
(OUT / "manifest.json").write_text(json.dumps(man, indent=1, ensure_ascii=False))
print("manifest files:", len(man["files"]))
print("variantA rec109 sha:", sha(out["A"][109])[:16])
print("variantB rec109 sha:", sha(out["B"][109])[:16])
print("tdl blob sha:", sha(tdl_blob)[:16], "size", len(tdl_blob))

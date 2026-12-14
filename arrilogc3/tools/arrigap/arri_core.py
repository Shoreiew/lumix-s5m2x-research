# -*- coding: utf-8 -*-
"""Core color-science helpers for report 176 (external LUT vs native ARRI LogC3)."""
import numpy as np

# ---------------- transfer functions ----------------
LOGC_A, LOGC_B, LOGC_C, LOGC_D = 5.555556, 0.052272, 0.247190, 0.385537
LOGC_E, LOGC_F, LOGC_CUT = 5.367655, 0.092809, 0.010591

VLOG_B, VLOG_C, VLOG_D = 0.00873, 0.241514, 0.598206
VLOG_E, VLOG_F, VLOG_CUT = 5.6, 0.125, 0.01


def logc3(x):
    x = np.asarray(x, float)
    return np.where(x > LOGC_CUT, LOGC_C * np.log10(np.maximum(LOGC_A * x + LOGC_B, 1e-12)) + LOGC_D,
                    LOGC_E * x + LOGC_F)


def logc3_inv(y):
    y = np.asarray(y, float)
    ycut = LOGC_E * LOGC_CUT + LOGC_F
    out = (np.power(10.0, (y - LOGC_D) / LOGC_C) - LOGC_B) / LOGC_A
    return np.where(y > ycut, out, (y - LOGC_F) / LOGC_E)


def vlog(x):
    x = np.asarray(x, float)
    return np.where(x >= VLOG_CUT, VLOG_C * np.log10(np.maximum(x + VLOG_B, 1e-12)) + VLOG_D,
                    VLOG_E * x + VLOG_F)


def vlog_inv(y):
    y = np.asarray(y, float)
    ycut = VLOG_E * VLOG_CUT + VLOG_F
    out = np.power(10.0, (y - VLOG_D) / VLOG_C) - VLOG_B
    return np.where(y >= ycut, out, (y - VLOG_F) / VLOG_E)


def rec709_oetf(x):
    x = np.asarray(x, float)
    return np.where(x < 0.018, 4.5 * x, 1.099 * np.power(np.maximum(x, 0), 0.45) - 0.099)


def rec709_eotf(y):
    y = np.asarray(y, float)
    return np.where(y < 0.081, y / 4.5, np.power((y + 0.099) / 1.099, 1 / 0.45))


# full-range <-> 10-bit video range
def full_to_video(c):
    return 64.0 + (219.0 / 255.0) * np.asarray(c, float)


def video_to_full(c):
    return (np.asarray(c, float) - 64.0) * (255.0 / 219.0)


# ---------------- matrices ----------------
def xy2XYZ(x, y):
    return np.array([x / y, 1.0, (1.0 - x - y) / y])


def rgb2xyz(prim, w=(0.3127, 0.3290)):
    M = np.array([xy2XYZ(*p) for p in prim]).T
    W = xy2XYZ(*w)
    S = np.linalg.solve(M, W)
    return M * S


REC709 = [(0.640, 0.330), (0.300, 0.600), (0.150, 0.060)]
AWG3 = [(0.6840, 0.3130), (0.2210, 0.8480), (0.0861, -0.1020)]
AWG4 = [(0.7347, 0.2653), (0.1150, 0.8260), (0.1570, 0.0180)]
VGAMUT = [(0.730, 0.280), (0.165, 0.840), (0.100, -0.030)]
P3D65 = [(0.680, 0.320), (0.265, 0.690), (0.150, 0.060)]

XYZ_REC = rgb2xyz(REC709)
XYZ_AWG3 = rgb2xyz(AWG3)
XYZ_VG = rgb2xyz(VGAMUT)


def mat(src_prim, dst_prim):
    return np.linalg.solve(rgb2xyz(dst_prim), rgb2xyz(src_prim))


M_AWG3_TO_REC = mat(AWG3, REC709)
M_VG_TO_REC = mat(VGAMUT, REC709)
M_VG_TO_AWG3 = mat(VGAMUT, AWG3)
M_AWG3_TO_VG = mat(AWG3, VGAMUT)


def rgb_to_xyz(rgb, prim):
    return np.asarray(rgb) @ rgb2xyz(prim).T


def xyz_to_rgb(xyz, prim):
    return np.asarray(xyz) @ np.linalg.inv(rgb2xyz(prim)).T


# ---------------- Lab / dE ----------------
def xyz_to_lab(xyz):
    xyz = np.asarray(xyz, float)
    white = np.array([0.95047, 1.0, 1.08883])
    t = xyz / white
    d = 6.0 / 29.0
    f = np.where(t > d ** 3, np.cbrt(t), t / (3 * d * d) + 4.0 / 29.0)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def de2000(lab1, lab2):
    lab1 = np.asarray(lab1, float); lab2 = np.asarray(lab2, float)
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]
    C1 = np.hypot(a1, b1); C2 = np.hypot(a2, b2)
    Cbar = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cbar ** 7 / (Cbar ** 7 + 25 ** 7 + 1e-30)))
    a1p = (1 + G) * a1; a2p = (1 + G) * a2
    C1p = np.hypot(a1p, b1); C2p = np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp = L2 - L1
    dCp = C2p - C1p
    dhp = h2p - h1p
    dhp = np.where(dhp > 180, dhp - 360, np.where(dhp < -180, dhp + 360, dhp))
    dhp = np.where(C1p * C2p == 0, 0, dhp)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp / 2))
    Lbar = (L1 + L2) / 2
    Cbarp = (C1p + C2p) / 2
    hbarp = (h1p + h2p) / 2
    hbarp = np.where(np.abs(h1p - h2p) > 180, hbarp + 180, hbarp)
    T = (1 - 0.17 * np.cos(np.radians(hbarp - 30)) + 0.24 * np.cos(np.radians(2 * hbarp))
         + 0.32 * np.cos(np.radians(3 * hbarp + 6)) - 0.20 * np.cos(np.radians(4 * hbarp - 63)))
    dtheta = 30 * np.exp(-((hbarp - 275) / 25) ** 2)
    RC = 2 * np.sqrt(Cbarp ** 7 / (Cbarp ** 7 + 25 ** 7 + 1e-30))
    SL = 1 + (0.015 * (Lbar - 50) ** 2) / np.sqrt(20 + (Lbar - 50) ** 2)
    SC = 1 + 0.045 * Cbarp
    SH = 1 + 0.015 * Cbarp * T
    RT = -np.sin(np.radians(2 * dtheta)) * RC
    return np.sqrt((dLp / SL) ** 2 + (dCp / SC) ** 2 + (dHp / SH) ** 2
                   + RT * (dCp / SC) * (dHp / SH))


def de76(lab1, lab2):
    return np.sqrt(np.sum((np.asarray(lab1) - np.asarray(lab2)) ** 2, -1))


# Macbeth 24 sRGB reference values
MACBETH_SRGB = np.array([
    [115, 82, 68], [194, 150, 130], [98, 122, 157], [87, 108, 67],
    [133, 128, 177], [103, 189, 170], [214, 126, 44], [80, 91, 166],
    [193, 90, 99], [94, 60, 108], [157, 188, 64], [224, 163, 46],
    [56, 61, 150], [70, 148, 73], [175, 54, 60], [231, 199, 31],
    [187, 86, 149], [8, 133, 161], [243, 243, 242], [200, 200, 200],
    [160, 160, 160], [122, 122, 121], [85, 85, 85], [52, 52, 52],
], float) / 255.0


def srgb_to_linear(c):
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


MACBETH_LIN = srgb_to_linear(MACBETH_SRGB)

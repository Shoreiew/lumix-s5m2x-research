# -*- coding: utf-8 -*-
"""check_live.py -- 只读：看 H0/S2 的补丁目标当前是什么值（约 24 帧 0x48）。

用途：判断上一次 S2/e1b 补丁是否还活在该机 DRAM 里。
  · 若 SDM10/TG/T0 都已是补丁值 ⇒ 只需再投 6 B（1 条描述符）+ 布防，请求数减半。
  · 若是原厂值 ⇒ 需要完整 7 条。

用法：python check_live.py
"""
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

TARGETS = [
    (0x4_1EAF9F60, 4, "SDM10 V_start/V_win (+0x18)", "e8007204", "1e00e60f"),
    (0x4_1EAF9F64, 4, "SDM10 V_total/h/v (+0x1C..+0x27)", None, None),
    (0x4_1EAF3B40, 6, "TG(10,5994) HD/HD2/VD", "530365035a07", "68026802280a"),
    (0x4_1EAF3B4C, 4, "TG(10,5994) linebase", "c8000000", "40010000"),
    (0x4_1EAF0DD2, 1, "map[10]", "03", "23"),
    (0x4_1EAD48C8, 4, "T0[46]", "0a000000", "07000000"),
]
VDOUT10_H = (0x4_1EAF1438 + 0x0C, 4, "VdOut[10] H", "c4170000", "c4170000")


def main():
    cam = el3warm.Cam(logpath=None, cap48=60, timeout=6000)
    print("anchor 0x48 0x08200000 = 0x%08X" % int.from_bytes(cam.read48(0x08200000), "little"))
    res = []
    for pa, ln, lab, patched, stock in TARGETS + [VDOUT10_H]:
        n = ln + (-ln % 4)
        b = cam.read48_range(pa, n)[:ln]
        h = b.hex()
        tag = ""
        if patched and h == patched:
            tag = "== 补丁值"
        elif stock and h == stock:
            tag = "== 原厂值"
        res.append((lab, pa, h, tag))
        print("  %-34s PA 0x%09X = %s  %s" % (lab, pa, h, tag))
    print()
    sdm_patched = res[0][2] == "e8007204"
    tg_h0 = res[2][2] == "530365035a07"
    tg_s2 = res[2][2] == "68026802280a"
    t0 = res[5][2] == "0a000000"
    print("SDM10 已打(U) = %s | TG=H0:%s TG=S2:%s | T0[46]=10:%s" % (sdm_patched, tg_h0, tg_s2, t0))
    if sdm_patched and tg_s2 and t0:
        print("=> 旧补丁仍在 DRAM：H0 只需投 6 B（1 条）+ 布防")
    elif sdm_patched and not tg_s2 and not tg_h0:
        print("=> SDM10 已打但 TG 是别的值，建议完整 7 条")
    else:
        print("=> 需要完整 7 条（295 B）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

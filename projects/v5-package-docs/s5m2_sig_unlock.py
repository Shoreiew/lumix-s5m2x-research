#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""s5m2_sig_unlock.py —— Lumix DC-S5M2 USB 服务模式检测与 eep_fix + 0x1801A 跳签工具

功能:
  1. 检测 USB 口状态，明确区分:
     - 04DA:2370 (USB 服务模式 — 可执行读写)
     - 04DA:2382 (普通 Tether/PTP 模式 — 提示重进服务模式)
     - 未检测到 Panasonic USB 设备
  2. 确认进入 04DA:2370 服务模式后，只读核对 eep_fix + 0x1801A (0x4_0F88_801A)
     以及可选的 V3.7 代码位基线 (0x4_1D1E_E8B4 == e0 00 00 54，只读不写)。
  3. 默认通过 0x76 将 0x4_0F88_801A 置为 0x0001（易失性跳签，不复原），并用 0x75 回读确认。

用法:
  python3 tools/s5m2_sig_unlock.py            # 检测 USB -> 确认服务模式 -> 写入 0x0001 跳签 -> 回读确认
  python3 tools/s5m2_sig_unlock.py --check    # 仅检测 USB 状态与 0x4_0F88_801A 当前值（100% 只读）
  python3 tools/s5m2_sig_unlock.py --wait     # 轮询等待 04DA:2370 服务模式上线后自动跳签
  python3 tools/s5m2_sig_unlock.py --restore  # 将 0x4_0F88_801A 恢复为 0x0000 并回读确认
  python3 tools/s5m2_sig_unlock.py --selftest # 离线自检（不访问 USB）
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ram_dump75 import addr_to_index, index_to_addr  # noqa: E402
from usb_write76 import Service76, build_frame_76  # noqa: E402

EEP_SIG_PHYS = 0x4_0F88_801A       # eep_fix + 0x1801A（跳签策略位，0x0001 = 跳过 ECDSA）
EEP_SIG_INDEX = 0x07C4400D         # (0x0F88801A // 2)
RTOS_SIG_INSN_PHYS = 0x4_1D1E_E8B4 # 只读基线参考：b.eq 0x11d1ee8d0 (e0 00 00 54)
RTOS_SIG_INSN_EXPECT = b"\xe0\x00\x00\x54"

VID_PANASONIC = 0x04DA
PID_SERVICE = 0x2370
PID_NORMAL = 0x2382


def inspect_macos_usb() -> tuple[str, list[str]]:
    """无侵入检测 macOS USB 总线上的 Panasonic 设备（不初始化 libusb，避免二次 init）。"""
    if sys.platform != "darwin":
        return "unknown", []
    try:
        out = subprocess.check_output(
            ["ioreg", "-p", "IOUSB", "-l", "-w", "0"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
    except Exception:
        return "unknown", []

    # 按设备节点粗略分段解析 idVendor / idProduct / USB Product Name
    blocks = re.split(r"\n(?=\s*[|+ ]*\+-o )", out)
    found = []
    state = "none"
    for blk in blocks:
        m_vid = re.search(r'"idVendor"\s*=\s*(\d+)', blk)
        m_pid = re.search(r'"idProduct"\s*=\s*(\d+)', blk)
        if not (m_vid and m_pid):
            continue
        vid = int(m_vid.group(1))
        pid = int(m_pid.group(1))
        if vid != VID_PANASONIC:
            continue
        m_name = re.search(r'"USB Product Name"\s*=\s*"([^"]+)"', blk)
        name = m_name.group(1) if m_name else "Panasonic USB"
        found.append(f"{name} ({vid:04X}:{pid:04X})")
        if pid == PID_SERVICE:
            state = "service"
        elif pid == PID_NORMAL and state != "service":
            state = "normal"
        elif state == "none":
            state = "other"
    return state, found


def read_u32(svc: Service76, phys: int) -> tuple[bytes | None, str | None]:
    idx = addr_to_index(phys)
    lo, err = svc.read_half(idx)
    if lo is None:
        return None, err
    hi, err = svc.read_half(idx + 1)
    if hi is None:
        return None, err
    return struct.pack("<HH", lo, hi), None


def selftest() -> int:
    assert addr_to_index(EEP_SIG_PHYS) == EEP_SIG_INDEX
    assert index_to_addr(EEP_SIG_INDEX) == EEP_SIG_PHYS
    f1 = build_frame_76(EEP_SIG_INDEX, 0x0001)
    assert len(f1) == 16
    assert f1[0:4] == b"\x08\x00\xff\x76"
    assert struct.unpack_from("<I", f1, 4)[0] == EEP_SIG_INDEX
    assert struct.unpack_from("<H", f1, 8)[0] == 0x0001
    assert f1[14] == (sum(f1[1:14]) & 0xFF)
    assert f1[15] == 0x00
    state, devs = inspect_macos_usb()
    print(f"✅ selftest 通过 | 目标=0x{EEP_SIG_PHYS:09X} (index=0x{EEP_SIG_INDEX:08X})")
    print(f"   写 0x0001 帧 = {f1.hex(' ')}")
    print(f"   当前 USB 检测 = {state} {devs}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Lumix S5M2 USB 服务模式检测与 eep_fix + 0x1801A (0x4_0F88_801A) 跳签工具"
    )
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="仅检测 USB 与当前跳签位（100%% 只读）")
    mode.add_argument("--restore", action="store_true", help="将 0x4_0F88_801A 恢复写回 0x0000")
    mode.add_argument("--selftest", action="store_true", help="离线自检（不访问 USB）")
    ap.add_argument("--wait", action="store_true", help="等待 04DA:2370 服务模式上线后再执行")
    ap.add_argument("--delay", type=float, default=0.002, help="事务节流间隔（秒，默认 0.002）")
    ap.add_argument("--skip-v37-check", action="store_true", help="跳过 0x4_1D1E_E8B4 只读基线核对")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    # 1. USB 口状态预检
    print("[1/4] 检测 USB 口状态...", flush=True)
    if args.wait:
        while True:
            state, devs = inspect_macos_usb()
            if state == "service":
                print(f"  ✅ 检测到服务模式设备：{', '.join(devs)}", flush=True)
                break
            elif state == "normal":
                print(f"  ⏳ 当前为普通模式 {', '.join(devs)}，请拔线关机后按 [Playback]+[AF-ON]+开机 2 秒再插线...", flush=True)
            else:
                print("  ⏳ 等待 Panasonic 04DA:2370 服务模式接入...", flush=True)
            time.sleep(1.5)
    else:
        state, devs = inspect_macos_usb()
        if state == "service":
            print(f"  ✅ 检测到服务模式设备：{', '.join(devs)}", flush=True)
        elif state == "normal":
            print(f"  ❌ 当前 USB 为普通模式：{', '.join(devs)}（非服务模式 04DA:2370）")
            print("  👉 请先拔掉 USB 并关机 → 按住 [Playback] + [AF-ON] 开机约 2 秒松手 → 再插 USB。")
            return 2
        elif state == "none":
            print("  ❌ USB 口未检测到任何 Panasonic (04DA) 设备。")
            print("  👉 请关机按住 [Playback] + [AF-ON] 开机约 2 秒松手后插 USB（或加 --wait 等待）。")
            return 2
        else:
            print(f"  ℹ️  预检结果={state} {devs}，尝试直接打开 libusb 04DA:2370...", flush=True)

    # 2. 打开 04DA:2370 服务模式通道
    print("[2/4] 打开 04DA:2370 服务模式会话...", flush=True)
    svc = Service76(delay=args.delay, wait=args.wait)
    try:
        # 3. 只读基线核对
        print("[3/4] 只读核对 eep_fix + 0x1801A (0x4_0F88_801A)...", flush=True)
        idx = addr_to_index(EEP_SIG_PHYS)
        cur, err = svc.read_half(idx)
        if cur is None:
            print(f"  ❌ 0x75 读取 0x{EEP_SIG_PHYS:09X} 失败：{err}")
            return 3
        print(f"  ✅ 当前 0x{EEP_SIG_PHYS:09X} (index=0x{idx:08X}) = 0x{cur:04X}", flush=True)

        if not args.skip_v37_check:
            insn, ierr = read_u32(svc, RTOS_SIG_INSN_PHYS)
            if insn is None:
                print(f"  ⚠️  只读核对 0x{RTOS_SIG_INSN_PHYS:09X} 失败：{ierr}")
            elif insn == RTOS_SIG_INSN_EXPECT:
                print(f"  ✅ V3.7 RTOS 基线匹配：0x{RTOS_SIG_INSN_PHYS:09X} = {insn.hex(' ')} (b.eq)")
            else:
                print(f"  ⚠️  0x{RTOS_SIG_INSN_PHYS:09X} = {insn.hex(' ')}（预期 V3.7 为 e0 00 00 54），请确认固件版本！")

        if args.check:
            status_str = "已跳签 (0x0001)" if cur == 0x0001 else ("未跳签 (0x0000)" if cur == 0x0000 else f"异常值 (0x{cur:04X})")
            print(f"\n[只读模式结束] 服务模式在线 ✅ | eep_fix + 0x1801A = {status_str}")
            return 0

        if cur not in (0x0000, 0x0001):
            print(f"  ❌ 安全拦截：0x{EEP_SIG_PHYS:09X} 原值为异常值 0x{cur:04X}（非 0x0000/0x0001），拒绝写入！")
            return 4

        target_val = 0x0000 if args.restore else 0x0001
        action_name = "恢复原厂验签 (0x0000)" if args.restore else "开启跳签 (0x0001)"
        print(f"[4/4] 执行操作：{action_name}...", flush=True)

        if cur == target_val:
            print(f"  ✅ 0x{EEP_SIG_PHYS:09X} 当前已是 0x{target_val:04X}，无需重复写入。")
            return 0

        rep, werr = svc.write_half(idx, target_val)
        if rep is None:
            print(f"  ❌ 0x76 写入 0x{target_val:04X} 失败：{werr}")
            return 5
        print(f"  ✅ 0x76 写入 0x{target_val:04X} ACK = {rep['raw']} (op=0x{rep['op']:02X})", flush=True)

        after, rerr = svc.read_half(idx)
        if after is None:
            print(f"  ❌ 0x75 回读验证失败：{rerr}")
            return 6
        if after != target_val:
            print(f"  ❌ 回读不符：读到 0x{after:04X}，期望 0x{target_val:04X}")
            return 7

        print(f"  ✅ 0x75 回读验证通过：0x{EEP_SIG_PHYS:09X} = 0x{after:04X}")
        if not args.restore:
            print("\n🎉 跳签成功！请【不要关机】，直接拔掉 USB 线，进机身菜单：设置 → 固件版本 → 固件更新。")
        else:
            print("\n✅ 已易失性恢复为 0x0000。")
        return 0
    finally:
        svc.close()


if __name__ == "__main__":
    raise SystemExit(main())

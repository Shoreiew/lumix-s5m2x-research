#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""win_service_probe.py —— S5M2X 服务模式只读 RAM 探针（Windows / WinUSB）

安全边界：
- 只发 0x5c 读帧；
- 不调用 0x9c 写；
- 不刷机、不 reset；
- 单次失败立即停。

用法：
  python win_service_probe.py --read 0x80000000 --len 64
  python win_service_probe.py --read 0x80000000 --len 64 --ep 0x82
  python win_service_probe.py --read 0x80000000 --len 64 --recipient 0x40

控制请求 recipient：
  S5M2X 实测（2026-11-30）只接受 0x41（interface recipient），
  0x40（device recipient，S5 的写法）会被 STALL，err=22。
  默认已改为 0x41；跑 S5 时才需要 --recipient 0x40。

前置：
1. 相机进入 04da:2370 服务模式；
2. Windows 用 Zadig 把 04DA:2370 接口 0 绑定 WinUSB；
3. 安装 Python 3.x（无需 pip 包）。
"""
import argparse
import sys

from usb_link_win import LumixServiceUSB


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--read", type=lambda x: int(x, 0), default=0x80000000)
    ap.add_argument("--len", type=int, default=64)
    ap.add_argument("--ep", type=lambda x: int(x, 0), default=0x81)
    ap.add_argument("--recipient", type=lambda x: int(x, 0), default=0x41,
                    help="vendor control request type used as phase flag: "
                         "0x41 = interface recipient (S5M2X, measured 2026-11-30), "
                         "0x40 = device recipient (S5)")
    ap.add_argument("--timeout-ms", type=int, default=1500)
    a = ap.parse_args()
    try:
        dev = LumixServiceUSB(timeout_ms=a.timeout_ms, ctrl_recipient=a.recipient)
    except Exception as e:
        print("OPEN_FAILED:", repr(e))
        return 2
    dev.READ_EP = a.ep & 0xFF
    try:
        print(f"device {dev.device_path}")
        print(f"read 0x{0x5c:02x} addr=0x{a.read:08x} len={a.len} "
              f"ep=0x{dev.READ_EP:02x} ctrl=0x{dev.ctrl_request_type:02x}")
        data = dev.read_mem(a.read, a.len)
        print("OK", len(data))
        print(data.hex())
        return 0
    except Exception as e:
        print("READ_FAILED:", repr(e))
        return 1
    finally:
        dev.close()


if __name__ == "__main__":
    raise SystemExit(main())

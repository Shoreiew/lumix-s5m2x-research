#!/usr/bin/env python3
"""
lumix-dbg — Unified debugging CLI for DC-S5M2X (Local QEMU Emulator + Real Camera SSH/HDC)
Replaces single-channel hjshell with unified RTOS / Wi-Fi / Bluetooth / USB / Shell workflows.

Usage examples:
  lumix-dbg.py --target qemu --qmp /tmp/emu.qmp rtos lcd /tmp/lcd.ppm
  lumix-dbg.py --target qemu --qmp /tmp/emu.qmp rtos peek 0x400100000 0x40
  lumix-dbg.py --target ssh --host 192.168.7.2 wifi status
  lumix-dbg.py --target ssh --host 192.168.7.2 bt status
  lumix-dbg.py --target hdc exec "cat /proc/modules"
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile


def qmp_cmd(qmp_sock: str, cmd: str, arguments: dict | None = None) -> dict:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10.0)
    s.connect(qmp_sock)
    s.recv(4096)
    s.sendall(b'{"execute":"qmp_capabilities"}\n')
    s.recv(4096)
    req = {"execute": cmd}
    if arguments:
        req["arguments"] = arguments
    s.sendall((json.dumps(req) + "\n").encode())
    buf = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        buf += chunk
        if b"\n" in buf:
            break
    s.close()
    for line in buf.decode("utf-8", errors="replace").splitlines():
        try:
            obj = json.loads(line)
            if "return" in obj or "error" in obj:
                return obj
        except json.JSONDecodeError:
            pass
    return {"raw": buf.decode("utf-8", errors="replace")}


def run_remote(args, remote_cmd: str) -> int:
    if args.target == "ssh":
        cmd = ["ssh", "-o", "ConnectTimeout=10", f"{args.user}@{args.host}", remote_cmd]
        return subprocess.call(cmd)
    if args.target == "hdc":
        cmd = ["hdc", "shell", remote_cmd]
        return subprocess.call(cmd)
    print("ERROR: --target qemu does not support arbitrary shell exec without --serial; use rtos/lcd/peek or --target ssh/hdc", file=sys.stderr)
    return 1


def cmd_exec(args):
    return run_remote(args, args.command)


def cmd_push(args):
    if args.target == "ssh":
        return subprocess.call(["scp", args.local, f"{args.user}@{args.host}:{args.remote}"])
    if args.target == "hdc":
        return subprocess.call(["hdc", "file", "send", args.local, args.remote])
    print("ERROR: push requires --target ssh or --target hdc", file=sys.stderr)
    return 1


def cmd_pull(args):
    if args.target == "ssh":
        return subprocess.call(["scp", f"{args.user}@{args.host}:{args.remote}", args.local])
    if args.target == "hdc":
        return subprocess.call(["hdc", "file", "recv", args.remote, args.local])
    print("ERROR: pull requires --target ssh or --target hdc", file=sys.stderr)
    return 1


def cmd_rtos(args):
    if args.rtos_cmd == "lcd":
        if args.target != "qemu":
            print("ERROR: rtos lcd currently targets QEMU QMP screendump", file=sys.stderr)
            return 1
        res = qmp_cmd(args.qmp, "screendump", {"filename": os.path.abspath(args.out)})
        print(json.dumps(res, indent=2))
        return 0
    if args.rtos_cmd == "peek":
        pa = int(args.addr, 0)
        size = int(args.size, 0)
        if args.target == "qemu":
            with tempfile.NamedTemporaryFile(delete=False) as tf:
                tmp = tf.name
            try:
                qmp_cmd(args.qmp, "pmemsave", {"val": pa, "size": size, "filename": tmp})
                data = open(tmp, "rb").read()
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            for off in range(0, len(data), 16):
                chunk = data[off:off + 16]
                hx = " ".join(f"{b:02x}" for b in chunk)
                asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
                print(f"{pa + off:010x}: {hx:<47}  {asc}")
            return 0
        return run_remote(args, f"dd if=/dev/exmem bs=1 skip={pa} count={size} 2>/dev/null | hexdump -C")
    if args.rtos_cmd == "icc-status":
        if args.target == "qemu":
            args.addr = "0x400100000"
            args.size = "0x40"
            args.rtos_cmd = "peek"
            return cmd_rtos(args)
        return run_remote(args, "cat /proc/modules | grep -E 'icc|icsm|pvc_dfs'; ls -la /dev/icc* /dev/icsm /dev/exmem 2>/dev/null")
    return 1


def cmd_wifi(args):
    if args.wifi_cmd == "status":
        return run_remote(args, "ip -br addr; iw dev 2>/dev/null || true; lsmod | grep -iE 'ath10k|wlan|cfg80211'")
    if args.wifi_cmd == "sdio":
        return run_remote(args, "cat /sys/kernel/debug/mmc0/ios 2>/dev/null || dmesg | grep -iE 'mmc0|sdhci' | tail -n 20")
    return 1


def cmd_bt(args):
    if args.bt_cmd == "status":
        return run_remote(args, "hciconfig -a 2>/dev/null || btmgmt info 2>/dev/null || dmesg | grep -iE 'Bluetooth|QCA|ttyUSI' | tail -n 20")
    if args.bt_cmd == "mon":
        return run_remote(args, "btmon")
    return 1


def cmd_usb(args):
    if args.usb_cmd == "status":
        return run_remote(args, "ls -la /sys/class/udc/ /sys/kernel/config/usb_gadget/ 2>/dev/null; dmesg | grep -iE 'dwc3|udc|ncm|ffs' | tail -n 20")
    return 1


def main():
    p = argparse.ArgumentParser(description="lumix-dbg unified debugging CLI")
    p.add_argument("--target", choices=["qemu", "ssh", "hdc"], default="qemu")
    p.add_argument("--qmp", default="/tmp/s5m2.qmp", help="QEMU QMP unix socket path")
    p.add_argument("--host", default="192.168.7.2", help="Camera USB-C NCM or Wi-Fi IP")
    p.add_argument("--user", default="root", help="SSH user on camera")

    sub = p.add_subparsers(dest="sub", required=True)

    sp = sub.add_parser("exec", help="Execute shell command on camera")
    sp.add_argument("command")
    sp.set_defaults(func=cmd_exec)

    sp = sub.add_parser("push", help="Upload file to camera")
    sp.add_argument("local")
    sp.add_argument("remote")
    sp.set_defaults(func=cmd_push)

    sp = sub.add_parser("pull", help="Download file from camera")
    sp.add_argument("remote")
    sp.add_argument("local")
    sp.set_defaults(func=cmd_pull)

    sp = sub.add_parser("rtos", help="RTOS / shared-memory / LCD inspection")
    rsub = sp.add_subparsers(dest="rtos_cmd", required=True)
    r1 = rsub.add_parser("lcd", help="Capture QEMU LCD PPM screenshot")
    r1.add_argument("out")
    r2 = rsub.add_parser("peek", help="Read physical memory (PA)")
    r2.add_argument("addr")
    r2.add_argument("size", default="0x40", nargs="?")
    rsub.add_parser("icc-status", help="Inspect ICC/ICSM shared memory & modules")
    sp.set_defaults(func=cmd_rtos)

    sp = sub.add_parser("wifi", help="Wi-Fi & SDIO diagnostics")
    wsub = sp.add_subparsers(dest="wifi_cmd", required=True)
    wsub.add_parser("status")
    wsub.add_parser("sdio")
    sp.set_defaults(func=cmd_wifi)

    sp = sub.add_parser("bt", help="Bluetooth HCI diagnostics")
    bsub = sp.add_subparsers(dest="bt_cmd", required=True)
    bsub.add_parser("status")
    bsub.add_parser("mon")
    sp.set_defaults(func=cmd_bt)

    sp = sub.add_parser("usb", help="USB-C DWC3 / Gadget diagnostics")
    usub = sp.add_subparsers(dest="usb_cmd", required=True)
    usub.add_parser("status")
    sp.set_defaults(func=cmd_usb)

    args = p.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()

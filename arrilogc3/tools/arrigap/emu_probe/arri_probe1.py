#!/usr/bin/env python3
"""ARRI 移植运行时取证 #1：guest RAM 里找 gamma 命令块与记录副本，判定 +128 pedestal 在哪一级加。

流程:
1. direct_run 同款环境起完整上电链 (ROM stub -> loader1 -> U-Boot -> Linux -> app)。
2. 等 UART "bootup done" 或超时。
3. HMP pmemsave 抽 0x4_1C000000 起 320 MB guest RAM。
4. 本地(服务器)搜索:
   - gamma 命令块 magic (0x5B2D305B 0x9A1B2ABA 0x219C529B 0x911E8A2B)
   - V-Log X 数组前缀 (49 节点)
   - 通用记录头 31 0e 0a 00 00 00 00 00
   对每个命中打印 PA / Y[0..8]，区分静态副本与运行时副本。
"""
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP  # noqa: E402

QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
LENS = Path("/home/<user>/emu-lens")
OUT = Path("/home/<user>/emu-power/runs")
tag = sys.argv[1] if len(sys.argv) > 1 else "arri1"
out = OUT / f"arri-{tag}-{time.strftime('%H%M%S')}"
out.mkdir(parents=True, exist_ok=True)
work = Path(tempfile.mkdtemp(prefix="s5-arri-", dir="/tmp"))
qmp = work / "qmp"

env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
env.update(dict(
    S5M2_RTOS=str(E / "x27/rtos_x27.bin"),
    S5M2_RTOS_PAYLOAD=str(E / "06_compress_pr.v27x.bin"),
    S5M2_NAND_RAW=str(E / "nand/s5m2x-pristine.raw"),
    S5M2_BOOT_AFF3="1", S5M2_EXTRA_MEM="1", S5M2_RTOS_DELAY_MS="4000",
    S5M2_RTOS_MPIDR="1", S5M2_RTOS_HANDSHAKE="1", S5M2_RTOS_NOPSTART="1",
    S5M2_RTOS_HIRAM="1", S5M2_RTOS_L2FIX="1", S5M2_IPCU_SPI_QUIET="1",
    S5M2_NAND_CMD="1", S5M2_DISP="1", S5M2_GPU_VG="gc355", S5M2_MICON="1",
    S5M2_I2C="1", S5M2_KEYS="1", S5M2_BIS_SPI="1", S5M2_SENSOR_SYNC="1",
))
append = ("root=/dev/mtdblock0 "
          "slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 "
          "rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M rootdelay=30")
qemu = [QEMU, "-M", "s5m2", "-m", "4041M", "-smp", "4", "-display", "none",
        "-serial", "stdio", "-monitor", "none", "-no-reboot",
        "-kernel", str(E / "x27/kernel_x27.img"),
        "-dtb", str(LENS / "x27/dtb_x27_cam.dtb"),
        "-append", append,
        "-device", f"loader,file={E / 'x27/rfs1_x27.image'},addr=0x4012a0000,force-raw=on",
        "-device", f"loader,file={E / 'x27/rfs2_x27.image'},addr=0x4016a0000,force-raw=on",
        "-qmp", f"unix:{qmp},server=on,wait=off"]
for c in [LENS / "x27/dtb_x27_cam.dtb", E / "x27/dtb_x27_cam.dtb"]:
    if c.exists():
        qemu[qemu.index("-dtb") + 1] = str(c)
        break
(out / "cmdline.txt").write_text(" ".join(qemu) + "\n")
uart = (out / "uart.log").open("wb")
proc = subprocess.Popen(qemu, cwd=str(work), env=env, stdin=subprocess.DEVNULL,
                        stdout=uart, stderr=uart)
timeline = (out / "timeline.txt").open("w")
timeline.write("CMD " + " ".join(qemu) + "\n")


def wait_boot(seconds=180):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        time.sleep(5)
        try:
            tail = (out / "uart.log").read_bytes()[-4000:]
        except Exception:
            continue
        if b"bootup done" in tail or b"lcd" in tail.lower():
            return time.monotonic() - t0
    return -1.0


def hmp(q, line):
    r = q.cmd("human-monitor-command", **{"command-line": line})
    return r


def main():
    try:
        q = QMP(qmp)
        q.cmd("cont")
        print("cont", flush=True)
        tb = wait_boot()
        print("boot_wait", tb, flush=True)
        time.sleep(20)  # 让 ISP/gamma 上下文稳定
        ram = out / "ram1.bin"
        t0 = time.monotonic()
        hmp(q, "pmemsave 0x41c00000 0x14000000 %s" % ram)
        print("pmemsave done %.1fs size=%d" % (time.monotonic() - t0, ram.stat().st_size), flush=True)
        try:
            q.cmd("screendump", filename=str(out / "lcd.ppm"))
        except Exception as e:
            print("screendump fail", e, flush=True)
        q.cmd("quit")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
    timeline.write("DONE\n")
    timeline.close()
    # ---- 本地(服务器)搜索 ----
    data = ram.read_bytes()
    print("ram size", len(data), flush=True)
    BASE = 0x41C00000

    def pa(i):
        return BASE + i

    # 1) gamma 命令块 magic
    magic = struct.pack("<4I", 0x5B2D305B, 0x9A1B2ABA, 0x219C529B, 0x911E8A2B)
    hits = []
    s = 0
    while True:
        i = data.find(magic, s)
        if i < 0:
            break
        hits.append(i)
        s = i + 1
    print("== gamma cmd block magic hits:", len(hits), flush=True)
    blocks = []
    for i in hits:
        b0 = i - 0x254
        if b0 < 0:
            continue
        blocks.append(b0)
        x1 = data[b0 + 4:b0 + 4 + 0x62]
        y10 = data[b0 + 0x66:b0 + 0x66 + 0x62]
        y = data[b0 + 0x18C:b0 + 0x18C + 0x62]
        sl = data[b0 + 0x1EE:b0 + 0x1EE + 0x62]
        x2 = data[b0 + 0x12A:b0 + 0x12A + 0x62]
        print("block @ %#x (pa %#010x) mode=%02x shift=%02x" % (b0, pa(b0), data[b0], data[b0 + 1]), flush=True)
        print("  X[0..7] =", [hex(v) for v in struct.unpack("<8H", x1[:16])], flush=True)
        print("  X2==X1 ?", x2 == x1, flush=True)
        print("  Y10[0..7] =", [hex(v) for v in struct.unpack("<8H", y10[:16])], flush=True)
        print("  Y[0..7]  =", [hex(v) for v in struct.unpack("<8H", y[:16])], flush=True)
        print("  Y[-2:]   =", [hex(v) for v in struct.unpack("<2H", y[-4:])], flush=True)
        print("  slope[0..3] =", [hex(v) for v in struct.unpack("<4H", sl[:8])], flush=True)
    # 2) V-Log X 数组前缀
    vx = struct.pack("<16H", 0, 8, 12, 16, 20, 26, 32, 40, 48, 56, 64, 72, 80, 88, 96, 112)
    hits2 = []
    s = 0
    while True:
        i = data.find(vx, s)
        if i < 0:
            break
        hits2.append(i)
        s = i + 1
    print("== V-Log X-prefix hits:", len(hits2), flush=True)
    for i in hits2[:20]:
        rec = i - 0xC
        hdr = data[rec:rec + 12] if rec >= 0 else b""
        y = data[i + 0x62:i + 0x62 + 20]
        print("  hit pa=%#010x hdr=%s Y[0..9]=%s" % (
            pa(i), hdr.hex(' '), [hex(v) for v in struct.unpack("<10H", y)]), flush=True)
    # 3) 通用记录头扫描（找所有运行时记录副本）
    hdrpat = bytes.fromhex("310e0a0000000000")
    hits3 = []
    s = 0
    while True:
        i = data.find(hdrpat, s)
        if i < 0:
            break
        hits3.append(i)
        s = i + 1
    print("== generic rec-hdr hits:", len(hits3), flush=True)
    # 静态记录数组 PA 范围
    R0_PA = 0x41CA36000 + 0x1D0D1A0
    R1_PA = 0x41CA36000 + 0x1D13800
    stat = sum(1 for i in hits3 if R0_PA <= pa(i - 0) <= R1_PA)
    print("  static-array hits:", stat, flush=True)
    run = [i for i in hits3 if not (R0_PA <= pa(i) <= R1_PA + 0x200)]
    print("  non-static hits:", len(run), [hex(pa(i)) for i in run[:24]], flush=True)
    for i in run[:16]:
        rec = i
        x = data[rec + 0xC:rec + 0xC + 0x62]
        y = data[rec + 0x6E:rec + 0x6E + 0x62]
        xs = struct.unpack("<49H", x)
        ys = struct.unpack("<49H", y)
        print("  rec @ pa=%#010x X0..4=%s Y0..8=%s Yend=%d Xend=%d" % (
            pa(rec), [hex(v) for v in xs[:5]], [hex(v) for v in ys[:9]], ys[-1], xs[-1]), flush=True)
        ctx = rec - 0xFE
        blob = data[ctx - 0x40:ctx + 0x260]
        (out / ("ctx_%x.bin" % pa(ctx))).write_bytes(blob)
        print("    ctx dumped -> ctx_%x.bin (ctx pa=%#010x)" % (pa(ctx), pa(ctx)), flush=True)
        print("    ctx head u32:", [hex(v) for v in struct.unpack("<8I", data[ctx:ctx + 32])], flush=True)
        print("    ctx+0x1c0..0x1d0 u16:", [hex(v) for v in struct.unpack("<8H", data[ctx + 0x1c0:ctx + 0x1d0])], flush=True)
    print("PROBE1 DONE", flush=True)


main()

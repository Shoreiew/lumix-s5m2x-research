#!/usr/bin/env python3
"""ARRI 移植运行时取证 #2：pmemsave 相对路径版。抽高/低两个 RAM 窗口，搜 gamma 命令块与记录副本。"""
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
tag = sys.argv[1] if len(sys.argv) > 1 else "arri2"
out = OUT / f"arri-{tag}-{time.strftime('%H%M%S')}"
out.mkdir(parents=True, exist_ok=True)
work = out / "qemuwork"
work.mkdir(exist_ok=True)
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


def hmp(q, line):
    r = q.cmd("human-monitor-command", **{"command-line": line})
    if r:
        print("hmp[%s] -> %r" % (line[:40], r), flush=True)
    return r


def main():
    q = QMP(qmp)
    q.cmd("cont")
    print("cont", flush=True)
    # 等 bootup done（最多 170 s），再留 25 s 让 ISP 稳定
    t0 = time.monotonic()
    seen = False
    while time.monotonic() - t0 < 170:
        time.sleep(5)
        tail = (out / "uart.log").read_bytes()[-6000:]
        if b"bootup done" in tail:
            seen = True
            break
    print("bootup done seen:", seen, "at %.1fs" % (time.monotonic() - t0), flush=True)
    time.sleep(25)
    regions = [("ramhi.bin", 0x41C00000, 0x24000000),   # 0x4_1C000000..0x4_40000000 (576MB)
               ("ramlo.bin", 0x40000000, 0x1C000000)]   # 0x4_00000000..0x4_1C000000 (448MB)
    for name, base, size in regions:
        t1 = time.monotonic()
        hmp(q, "pmemsave 0x%x 0x%x %s" % (base, size, name))
        fp = work / name
        for _ in range(120):
            if fp.exists() and fp.stat().st_size == size:
                break
            time.sleep(1)
        print("dump %s base=%#x size=%#x -> %d bytes in %.1fs" % (
            name, base, size, fp.stat().st_size if fp.exists() else -1, time.monotonic() - t1), flush=True)
    try:
        q.cmd("screendump", filename=str(out / "lcd.ppm"))
    except Exception as e:
        print("screendump fail", e, flush=True)
    q.cmd("quit")
    proc.terminate()
    (out / "timeline.txt").write_text("DONE\n")
    # ---- 搜索 ----
    APP_PA = 0x41CA36000
    R0_PA = APP_PA + 0x1D0D1A0
    R1_PA = APP_PA + 0x1D13800
    magic = struct.pack("<4I", 0x5B2D305B, 0x9A1B2ABA, 0x219C529B, 0x911E8A2B)
    vx = struct.pack("<16H", 0, 8, 12, 16, 20, 26, 32, 40, 48, 56, 64, 72, 80, 88, 96, 112)
    hdrpat = bytes.fromhex("310e0a0000000000")
    summary = []
    for name, base, size in regions:
        fp = work / name
        if not fp.exists():
            continue
        data = fp.read_bytes()
        print("== region %s base=%#x size=%#x" % (name, base, size), flush=True)

        def pa(i):
            return base + i
        # 1) 命令块
        hits = []
        s = 0
        while True:
            i = data.find(magic, s)
            if i < 0:
                break
            hits.append(i - 0x254)
            s = i + 1
        print("cmd blocks:", len(hits), flush=True)
        for bi, b0 in enumerate(hits[:8]):
            x1 = data[b0 + 4:b0 + 4 + 0x62]
            y10 = data[b0 + 0x66:b0 + 0x66 + 0x62]
            yv = data[b0 + 0x18C:b0 + 0x18C + 0x62]
            x2 = data[b0 + 0x12A:b0 + 0x12A + 0x62]
            xs = struct.unpack("<49H", x1)
            ys = struct.unpack("<49H", yv)
            y10s = struct.unpack("<49H", y10)
            print("  block[%d] @pa=%#011x mode=%d shift=%d X==X2:%s" % (
                bi, pa(b0), data[b0], data[b0 + 1], x2 == x1), flush=True)
            print("    X[0..10] =", [hex(v) for v in xs[:11]], flush=True)
            print("    Y[0..10] =", [hex(v) for v in ys[:11]], flush=True)
            print("    Y10[0..10]=", [hex(v) for v in y10s[:11]], flush=True)
            print("    Y[-3:] = %s X[-3:] = %s" % ([hex(v) for v in ys[-3:]], [hex(v) for v in xs[-3:]]), flush=True)
            (out / ("block_%d_%x.bin" % (bi, pa(b0)))).write_bytes(data[b0 - 0x40:b0 + 0x290])
        # 2) V-Log X 前缀
        hits2 = []
        s = 0
        while True:
            i = data.find(vx, s)
            if i < 0:
                break
            hits2.append(i)
            s = i + 1
        print("V-Log X-prefix hits:", len(hits2), flush=True)
        for i in hits2[:12]:
            rec = i - 0xC
            in_static = R0_PA <= pa(rec) < R1_PA
            y = data[i + 0x62:i + 0x62 + 20]
            print("  pa=%#011x static=%s Y[0..9]=%s" % (
                pa(i), in_static, [hex(v) for v in struct.unpack("<10H", y)]), flush=True)
        # 3) 通用记录头
        hits3 = []
        s = 0
        while True:
            i = data.find(hdrpat, s)
            if i < 0:
                break
            hits3.append(i)
            s = i + 1
        run = [i for i in hits3 if not (R0_PA <= pa(i) < R1_PA + 0x400)]
        print("rec-hdr hits total=%d non-static=%d" % (len(hits3), len(run)), flush=True)
        for i in run[:14]:
            rec = i
            xs = struct.unpack("<49H", data[rec + 0xC:rec + 0xC + 0x62])
            ys = struct.unpack("<49H", data[rec + 0x6E:rec + 0x6E + 0x62])
            print("  rec @pa=%#011x X[0..5]=%s Y[0..8]=%s Yend=%d" % (
                pa(rec), [hex(v) for v in xs[:6]], [hex(v) for v in ys[:9]], ys[-1]), flush=True)
            ctx = rec - 0xFE
            blob = data[ctx - 0x40:ctx + 0x300]
            (out / ("ctx_%x.bin" % pa(ctx))).write_bytes(blob)
            print("    ctx @pa=%#011x u32[0..7]=%s" % (
                pa(ctx), [hex(v) for v in struct.unpack("<8I", data[ctx:ctx + 32])]), flush=True)
    print("PROBE2 DONE", flush=True)


main()

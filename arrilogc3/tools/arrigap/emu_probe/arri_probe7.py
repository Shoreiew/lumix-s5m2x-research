#!/usr/bin/env python3
"""取证 #7：xp 读 SEN/CE/sen-filters 寄存器区，找黑位（1024/760/744）配置。"""
import os, re, struct, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP

QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
out = Path("/home/<user>/emu-power/runs/arri-xp7-%s" % time.strftime('%H%M%S'))
out.mkdir(parents=True, exist_ok=True)
work = out / "qw"; work.mkdir(exist_ok=True); qmp = work / "qmp"
env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
env.update(dict(
    S5M2_RTOS=str(E / "x27/rtos_x27.bin"), S5M2_RTOS_PAYLOAD=str(E / "06_compress_pr.v27x.bin"),
    S5M2_NAND_RAW=str(E / "nand/s5m2x-pristine.raw"), S5M2_BOOT_AFF3="1", S5M2_EXTRA_MEM="1",
    S5M2_RTOS_DELAY_MS="4000", S5M2_RTOS_MPIDR="1", S5M2_RTOS_HANDSHAKE="1", S5M2_RTOS_NOPSTART="1",
    S5M2_RTOS_HIRAM="1", S5M2_RTOS_L2FIX="1", S5M2_IPCU_SPI_QUIET="1", S5M2_NAND_CMD="1",
    S5M2_DISP="1", S5M2_GPU_VG="gc355", S5M2_MICON="1", S5M2_I2C="1", S5M2_KEYS="1",
    S5M2_BIS_SPI="1", S5M2_SENSOR_SYNC="1", S5M2_MODE_DIAL="v",
))
append = ("root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 "
          "rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M rootdelay=30")
qemu = [QEMU, "-M", "s5m2", "-m", "4041M", "-smp", "4", "-display", "none", "-serial", "stdio",
        "-monitor", "none", "-no-reboot", "-kernel", str(E / "x27/kernel_x27.img"),
        "-dtb", str(E / "x27/dtb_x27_cam.dtb"), "-append", append,
        "-device", f"loader,file={E / 'x27/rfs1_x27.image'},addr=0x4012a0000,force-raw=on",
        "-device", f"loader,file={E / 'x27/rfs2_x27.image'},addr=0x4016a0000,force-raw=on",
        "-qmp", f"unix:{qmp},server=on,wait=off"]
uart = (out / "uart.log").open("wb")
proc = subprocess.Popen(qemu, cwd=str(work), env=env, stdin=subprocess.DEVNULL, stdout=uart, stderr=uart)
q = QMP(qmp); q.cmd("cont")
t0 = time.monotonic()
while time.monotonic() - t0 < 170:
    time.sleep(5)
    if b"bootup done" in (out / "uart.log").read_bytes()[-6000:]:
        break
print("boot ok %.0fs" % (time.monotonic() - t0), flush=True)
time.sleep(40)

REGIONS = [
    ("sentop", 0x16000000, 0x400),
    ("sengrp", 0x16000800, 0x6800),      # sensor banks + 其它
    ("senfilters", 0x16007800, 0x7400),
    ("pwch", 0x16007000, 0x800),
    ("sro", 0x16100000, 0x8000),
    ("b2b", 0x16200000, 0x8000),
    ("ltm", 0x16240000, 0x4000),
    ("tdnr", 0x162c0000, 0x8000),
]
allw = {}
for name, base, size in REGIONS:
    words = {}
    CH = 256
    for start in range(0, size, CH * 4):
        line = "xp /%dxw 0x%x" % (CH, base + start)
        r = q.cmd("human-monitor-command", **{"command-line": line}) or ""
        for m in re.finditer(r"([0-9a-f]{8,16}):\s+((?:0x[0-9a-f]{8}\s*)+)", r):
            addr = int(m.group(1), 16)
            vals = [int(x, 16) for x in m.group(2).split()]
            for i, v in enumerate(vals):
                words[addr + 4 * i] = v
    allw[name] = words
    nz = [(o, v) for o, v in sorted(words.items()) if v]
    print("== %s (%#x): regs=%d nonzero=%d" % (name, base, len(words), len(nz)), flush=True)
    for o, v in nz[:40]:
        mark = ""
        if v in (0x400, 0x2F8, 0x2E8, 1024, 760, 744):
            mark = "  <<< PEDESTAL?"
        print("   +%05x = %08x%s" % (o - base, v, mark), flush=True)
    (out / ("regs_%s.txt" % name)).write_text("\n".join("%08x %08x" % (o, v) for o, v in sorted(words.items())))
try:
    q.cmd("quit")
except Exception:
    pass
proc.terminate()
print("PROBE7 DONE", flush=True)

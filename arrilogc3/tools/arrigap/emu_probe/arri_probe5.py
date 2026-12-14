#!/usr/bin/env python3
"""取证 #5：xp 直读活体 R2Y 寄存器 (PA 0x16300000..0x16309400)。"""
import os, re, struct, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP

QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
out = Path("/home/<user>/emu-power/runs/arri-xp5-%s" % time.strftime('%H%M%S'))
out.mkdir(parents=True, exist_ok=True)
work = out / "qw"; work.mkdir(exist_ok=True); qmp = work / "qmp"
env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
env.update(dict(
    S5M2_RTOS=str(E / "x27/rtos_x27.bin"), S5M2_RTOS_PAYLOAD=str(E / "06_compress_pr.v27x.bin"),
    S5M2_NAND_RAW=str(E / "nand/s5m2x-pristine.raw"), S5M2_BOOT_AFF3="1", S5M2_EXTRA_MEM="1",
    S5M2_RTOS_DELAY_MS="4000", S5M2_RTOS_MPIDR="1", S5M2_RTOS_HANDSHAKE="1", S5M2_RTOS_NOPSTART="1",
    S5M2_RTOS_HIRAM="1", S5M2_RTOS_L2FIX="1", S5M2_IPCU_SPI_QUIET="1", S5M2_NAND_CMD="1",
    S5M2_DISP="1", S5M2_GPU_VG="gc355", S5M2_MICON="1", S5M2_I2C="1", S5M2_KEYS="1",
    S5M2_BIS_SPI="1", S5M2_SENSOR_SYNC="1",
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
time.sleep(20)

BASE = 0x16300000
SIZE = 0x9400
words = {}
CH = 256  # words per xp call
for start in range(0, SIZE, CH * 4):
    line = "xp /%dxw 0x%x" % (CH, BASE + start)
    r = q.cmd("human-monitor-command", **{"command-line": line}) or ""
    for m in re.finditer(r"([0-9a-f]{8,16}):\s+((?:0x[0-9a-f]{8}\s*)+)", r):
        addr = int(m.group(1), 16)
        vals = [int(x, 16) for x in m.group(2).split()]
        for i, v in enumerate(vals):
            words[addr + 4 * i] = v
print("regs read:", len(words), flush=True)
(out / "r2y_regs.txt").write_text("\n".join("%05x %08x" % (o, v) for o, v in sorted(words.items())))
nz = [(o, v) for o, v in sorted(words.items()) if v]
print("nonzero regs:", len(nz), flush=True)
for o, v in nz[:100]:
    print("  +%05x = %08x" % (o, v), flush=True)
def u16(o): return words.get(BASE + o, 0) & 0xFFFF
def u32(o): return words.get(BASE + o, 0)
print("GMCTL  +0x2220 =", hex(u32(0x2220)), flush=True)
print("TCCTL  +0x2100 =", hex(u32(0x2100)), flush=True)
print("CC2CTL +0x2E00 =", hex(u32(0x2E00)), flush=True)
print("CC2K   +0x2E20..+0x2E33 =", [hex(u16(0x2E20 + 2 * i)) for i in range(10)], flush=True)
print("CC2X   +0x2E40/44/48 =", [hex(u32(0x2E40 + 4 * i)) for i in range(3)], flush=True)
print("GMAL   +0x2480.. =", [hex(u16(0x2480 + 2 * i)) for i in range(12)], flush=True)
print("GMYB   +0x2C80.. =", [hex(u16(0x2C80 + 2 * i)) for i in range(12)], flush=True)
print("GMYB   +0x2C90..(+0x16C 后段) =", [hex(u16(0x2C90 + 2 * i)) for i in range(12)], flush=True)
try:
    q.cmd("quit")
except Exception:
    pass
proc.terminate()
print("PROBE5 DONE", flush=True)

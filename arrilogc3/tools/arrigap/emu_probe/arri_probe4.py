#!/usr/bin/env python3
"""取证 #4：dump 活体 R2Y/ISP 寄存器块 (PA 0x16300000..0x16380000) + gamma 命令块搜索。"""
import struct, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP

QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
OUT = Path("/home/<user>/emu-power/runs")
tag = "arri4"
out = OUT / f"arri-{tag}-{time.strftime('%H%M%S')}"
out.mkdir(parents=True, exist_ok=True)
work = out / "qemuwork"; work.mkdir(exist_ok=True); qmp = work / "qmp"
env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
import os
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
def h(line):
    r = q.cmd("human-monitor-command", **{"command-line": line})
    if r: print("hmp[%s] -> %r" % (line[:40], r), flush=True)
    return r or ""
h("dump-guest-memory r2y.elf 0x16300000 0x80000")
time.sleep(2)
# 也 dump app 的 gamma 命令块候选区域 + ctx 一带（已知的 runtime cache 窗口）
h("dump-guest-memory cache.elf 0x415ca5800 0x4000")
time.sleep(1)
q.cmd("quit"); proc.terminate()
(out / "timeline.txt").write_text("DONE\n")

# 解析 r2y.elf
fp = work / "r2y.elf"
b = fp.read_bytes()
phoff = struct.unpack_from("<Q", b, 0x20)[0]
phentsize = struct.unpack_from("<H", b, 0x36)[0]
phnum = struct.unpack_from("<H", b, 0x38)[0]
segs = []
for i in range(phnum):
    o = phoff + i * phentsize
    if struct.unpack_from("<I", b, o)[0] != 1:
        continue
    _, _, p_offset, _, p_paddr, p_filesz, _, _ = struct.unpack_from("<IIQQQQQQ", b, o)
    segs.append((p_paddr, p_filesz, p_offset))
def rd(pa, n):
    for paddr, filesz, off in segs:
        if paddr <= pa and pa + n <= paddr + filesz:
            return b[off + (pa - paddr):off + (pa - paddr) + n]
    return None
regs = rd(0x16300000, 0x80000)
print("r2y block read:", len(regs) if regs else None, flush=True)
if regs:
    def u32(o): return struct.unpack_from("<I", regs, o)[0]
    def u16(o): return struct.unpack_from("<H", regs, o)[0]
    print("GMCTL  (+0x2220) =", hex(u32(0x2220)), flush=True)
    print("TCCTL  (+0x2100) =", hex(u32(0x2100)), flush=True)
    print("CC2CTL (+0x2E00) =", hex(u32(0x2E00)), flush=True)
    print("CC2 K  (+0x2E20..+0x2E33) =", [hex(u16(0x2E20 + 2 * i)) for i in range(10)], flush=True)
    print("CC2 X  (+0x2E40/44/48) =", [hex(u32(0x2E40 + 4 * i)) for i in range(3)], flush=True)
    # 非零寄存器热图
    nz = []
    for o in range(0, 0x80000, 4):
        v = u32(o)
        if v:
            nz.append((o, v))
    print("nonzero regs:", len(nz), flush=True)
    for o, v in nz[:80]:
        print("  +%05x = %08x" % (o, v), flush=True)
    # GMAL/GMYB 区域
    print("GMAL X (+0x2480..) =", [hex(u16(0x2480 + 2 * i)) for i in range(8)], flush=True)
    print("GMYB Y (+0x2C80..) =", [hex(u16(0x2C80 + 2 * i)) for i in range(8)], flush=True)
print("PROBE4 DONE", flush=True)

#!/usr/bin/env python3
"""取证 #6：视频模式（S5M2_MODE_DIAL=v）下读活体 R2Y 寄存器 + 搜 gamma 命令块。"""
import os, re, struct, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP

QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
out = Path("/home/<user>/emu-power/runs/arri-xp6-%s" % time.strftime('%H%M%S'))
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
    S5M2_MODE_DIAL="v",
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
time.sleep(40)  # 给模式切换/取景启动留时间

BASE = 0x16300000
SIZE = 0x9400
def read_regs():
    words = {}
    CH = 256
    for start in range(0, SIZE, CH * 4):
        line = "xp /%dxw 0x%x" % (CH, BASE + start)
        r = q.cmd("human-monitor-command", **{"command-line": line}) or ""
        for m in re.finditer(r"([0-9a-f]{8,16}):\s+((?:0x[0-9a-f]{8}\s*)+)", r):
            addr = int(m.group(1), 16)
            vals = [int(x, 16) for x in m.group(2).split()]
            for i, v in enumerate(vals):
                words[addr + 4 * i] = v
    return words
w1 = read_regs()
nz1 = [(o, v) for o, v in sorted(w1.items()) if v]
print("regs nonzero t1:", len(nz1), flush=True)
for o, v in nz1[:60]:
    print("  +%05x = %08x" % (o, v), flush=True)
def u16(w, o): return w.get(BASE + o, 0) & 0xFFFF
def u32(w, o): return w.get(BASE + o, 0)
print("GMCTL  +0x2220 =", hex(u32(w1, 0x2220)), flush=True)
print("CC2CTL +0x2E00 =", hex(u32(w1, 0x2E00)), flush=True)
print("CC2K   =", [hex(u16(w1, 0x2E20 + 2 * i)) for i in range(10)], flush=True)
print("CC2X   =", [hex(u32(w1, 0x2E40 + 4 * i)) for i in range(3)], flush=True)
print("GMAL   =", [hex(u16(w1, 0x2480 + 2 * i)) for i in range(12)], flush=True)
print("GMYB   =", [hex(u16(w1, 0x2C80 + 2 * i)) for i in range(12)], flush=True)
(out / "r2y_regs_t1.txt").write_text("\n".join("%05x %08x" % (o, v) for o, v in sorted(w1.items())))

# RAM 搜 gamma 命令块 magic（高区 + 低区各一段）
magic = struct.pack("<4I", 0x5B2D305B, 0x9A1B2ABA, 0x219C529B, 0x911E8A2B)
vx = struct.pack("<16H", 0, 8, 12, 16, 20, 26, 32, 40, 48, 56, 64, 72, 80, 88, 96, 112)
hdrpat = bytes.fromhex("310e0a0000000000")
def search_elf(name, base, size, pats):
    hmp = "dump-guest-memory %s 0x%x 0x%x" % (name, base, size)
    r = q.cmd("human-monitor-command", **{"command-line": hmp})
    if r:
        print("dump %s -> %r" % (name, r[:80]), flush=True)
        return
    fp = work / name
    for _ in range(120):
        if fp.exists() and fp.stat().st_size > 0x2000:
            break
        time.sleep(1)
    time.sleep(2)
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
    for pn, pat in pats:
        hits = []
        for paddr, filesz, off in segs:
            s = 0
            while True:
                i = b.find(pat, s)
                if i < 0:
                    break
                hits.append(paddr + (i - off))
                s = i + 1
                if len(hits) > 12:
                    break
        print("  [%s] hits=%d %s" % (pn, len(hits), [hex(x) for x in hits[:10]]), flush=True)
        if pn == "magic" and hits:
            for h in hits[:6]:
                b0 = h - 0x254
                for paddr, filesz, off in segs:
                    if paddr <= b0 and b0 + 0x290 <= paddr + filesz:
                        blk = b[off + (b0 - paddr):off + (b0 - paddr) + 0x290]
                        x1 = struct.unpack("<49H", blk[4:0x66])
                        y10 = struct.unpack("<49H", blk[0x66:0xC8])
                        yv = struct.unpack("<49H", blk[0x18C:0x1EE])
                        print("    blk@%#x mode=%d shift=%d X[0..6]=%s Y[0..6]=%s Y10[0..6]=%s Y10end=%d" % (
                            b0, blk[0], blk[1],
                            [hex(t) for t in x1[:7]], [hex(t) for t in yv[:7]],
                            [hex(t) for t in y10[:7]], y10[-1]), flush=True)
                        (out / ("gblk_%x.bin" % b0)).write_bytes(blk)
                        break
search_elf("ram_heap.elf", 0x410000000, 0x8000000,
           [("magic", magic), ("vlogX", vx), ("hdr", hdrpat)])
try:
    q.cmd("quit")
except Exception:
    pass
proc.terminate()
print("PROBE6 DONE", flush=True)

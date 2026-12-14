#!/usr/bin/env python3
"""ARRI 取证 #3：dump-guest-memory 版（pmemsave 大块写零的坑绕开）。"""
import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP  # noqa: E402

QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
OUT = Path("/home/<user>/emu-power/runs")
tag = sys.argv[1] if len(sys.argv) > 1 else "arri3"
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
        "-dtb", str(E / "x27/dtb_x27_cam.dtb"),
        "-append", append,
        "-device", f"loader,file={E / 'x27/rfs1_x27.image'},addr=0x4012a0000,force-raw=on",
        "-device", f"loader,file={E / 'x27/rfs2_x27.image'},addr=0x4016a0000,force-raw=on",
        "-qmp", f"unix:{qmp},server=on,wait=off"]
(out / "cmdline.txt").write_text(" ".join(qemu) + "\n")
uart = (out / "uart.log").open("wb")
proc = subprocess.Popen(qemu, cwd=str(work), env=env, stdin=subprocess.DEVNULL,
                        stdout=uart, stderr=uart)


def hmp(q, line):
    r = q.cmd("human-monitor-command", **{"command-line": line})
    if r:
        print("hmp[%s] -> %r" % (line[:40], r), flush=True)
    return r


def load_elf_map(path):
    """返回 [(paddr, filesz, file_off), ...]"""
    b = Path(path).read_bytes()[:0x2000]
    phoff = struct.unpack_from("<Q", b, 0x20)[0]
    phentsize = struct.unpack_from("<H", b, 0x36)[0]
    phnum = struct.unpack_from("<H", b, 0x38)[0]
    segs = []
    f = open(path, "rb")
    for i in range(phnum):
        o = phoff + i * phentsize
        t = struct.unpack_from("<I", b, o)[0]
        if t != 1:
            continue
        _, _, p_offset, _, p_paddr, p_filesz, _, _ = struct.unpack_from("<IIQQQQQQ", b, o)
        segs.append((p_paddr, p_filesz, p_offset))
    return segs, f


def main():
    q = QMP(qmp)
    q.cmd("cont")
    t0 = time.monotonic()
    seen = False
    while time.monotonic() - t0 < 170:
        time.sleep(5)
        if b"bootup done" in (out / "uart.log").read_bytes()[-6000:]:
            seen = True
            break
    print("bootup done:", seen, "%.1fs" % (time.monotonic() - t0), flush=True)
    time.sleep(25)
    regions = [("memhi.elf", 0x41C000000, 0x24000000),
               ("memlo.elf", 0x400000000, 0x1C000000)]
    maps = {}
    files = {}
    for name, base, size in regions:
        t1 = time.monotonic()
        hmp(q, "dump-guest-memory %s 0x%x 0x%x" % (name, base, size))
        fp = work / name
        for _ in range(240):
            if fp.exists() and fp.stat().st_size > 0x2000:
                break
            time.sleep(1)
        time.sleep(2)
        segs, f = load_elf_map(fp)
        files[name] = f
        maps[name] = (base, size, segs)
        print("dump %s -> %d bytes, segs=%s in %.1fs" % (
            name, fp.stat().st_size, [(hex(a), hex(z)) for a, z, _ in segs], time.monotonic() - t1), flush=True)
    try:
        q.cmd("screendump", filename=str(out / "lcd.ppm"))
    except Exception as e:
        print("screendump fail", e, flush=True)
    q.cmd("quit")
    proc.terminate()
    (out / "timeline.txt").write_text("DONE\n")

    APP_PA = 0x41CA36000
    R0_PA = APP_PA + 0x1D0D1A0
    R1_PA = APP_PA + 0x1D13800
    magic = struct.pack("<4I", 0x5B2D305B, 0x9A1B2ABA, 0x219C529B, 0x911E8A2B)
    vx = struct.pack("<16H", 0, 8, 12, 16, 20, 26, 32, 40, 48, 56, 64, 72, 80, 88, 96, 112)
    hdrpat = bytes.fromhex("310e0a0000000000")

    def read(name, pa, n):
        base, size, segs = maps[name]
        f = files[name]
        for paddr, filesz, off in segs:
            if paddr <= pa and pa + n <= paddr + filesz:
                f.seek(off + (pa - paddr))
                return f.read(n)
        return None

    def search(name, pat, limit=4000):
        base, size, segs = maps[name]
        f = files[name]
        hits = []
        for paddr, filesz, off in segs:
            CH = 0x1000000
            ov = b""
            pos = 0
            while pos < filesz:
                n = min(CH, filesz - pos)
                f.seek(off + pos)
                buf = ov + f.read(n)
                abs_base = paddr + pos - len(ov)
                s = 0
                while True:
                    i = buf.find(pat, s)
                    if i < 0:
                        break
                    hits.append(abs_base + i)
                    s = i + 1
                    if len(hits) > limit:
                        return hits
                ov = buf[-(len(pat) - 1):] if len(pat) > 1 else b""
                pos += n
        return hits

    for name, base, size in regions:
        print("== region", name, hex(base), hex(size), flush=True)
        hits = search(name, magic)
        print("cmd-block magic hits:", len(hits), flush=True)
        for bi, b0 in enumerate(hits[:10]):
            blk = read(name, b0, 0x290)
            if blk is None:
                continue
            x1 = blk[4:4 + 0x62]
            y10 = blk[0x66:0x66 + 0x62]
            yv = blk[0x18C:0x18C + 0x62]
            x2 = blk[0x12A:0x12A + 0x62]
            xs = struct.unpack("<49H", x1)
            ys = struct.unpack("<49H", yv)
            y10s = struct.unpack("<49H", y10)
            print("  block[%d] @pa=%#x mode=%d shift=%d X2==X1:%s" % (
                bi, b0, blk[0], blk[1], x2 == x1), flush=True)
            print("    X[0..10] =", [hex(v) for v in xs[:11]], flush=True)
            print("    Y[0..10] =", [hex(v) for v in ys[:11]], flush=True)
            print("    Y10[0..10]=", [hex(v) for v in y10s[:11]], flush=True)
            print("    Y[-3:]=%s X[-3:]=%s" % ([hex(v) for v in ys[-3:]], [hex(v) for v in xs[-3:]]), flush=True)
            (out / ("block_%d_%x.bin" % (bi, b0))).write_bytes(blk)
        h2 = search(name, vx, 200)
        print("V-Log X-prefix hits:", len(h2), flush=True)
        for i in h2[:12]:
            rec = i - 0xC
            in_static = R0_PA <= rec < R1_PA
            yb = read(name, i + 0x62, 20)
            print("  pa=%#x static=%s Y[0..9]=%s" % (
                i, in_static, [hex(v) for v in struct.unpack("<10H", yb)] if yb else None), flush=True)
        h3 = search(name, hdrpat, 3000)
        run = [i for i in h3 if not (R0_PA <= i < R1_PA + 0x400)]
        print("rec-hdr hits total=%d non-static=%d" % (len(h3), len(run)), flush=True)
        for i in run[:16]:
            xs = struct.unpack("<49H", read(name, i + 0xC, 0x62))
            ys = struct.unpack("<49H", read(name, i + 0x6E, 0x62))
            print("  rec @pa=%#x X[0..5]=%s Y[0..8]=%s Yend=%d" % (
                i, [hex(v) for v in xs[:6]], [hex(v) for v in ys[:9]], ys[-1]), flush=True)
            ctx = i - 0xFE
            blob = read(name, ctx - 0x40, 0x340)
            if blob:
                (out / ("ctx_%x.bin" % ctx)).write_bytes(blob)
                print("    ctx @pa=%#x u32[0..7]=%s" % (
                    ctx, [hex(v) for v in struct.unpack("<8I", blob[0x40:0x60])]), flush=True)
    for f in files.values():
        f.close()
    print("PROBE3 DONE", flush=True)


main()

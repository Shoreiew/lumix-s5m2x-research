#!/usr/bin/env python3
import os, struct, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP
QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x")
out = Path("/home/<user>/emu-power/runs/arri-dr-%s" % time.strftime('%H%M%S')); out.mkdir(parents=True, exist_ok=True)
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
time.sleep(8)
def h(line):
    r = q.cmd("human-monitor-command", **{"command-line": line})
    if r: print("hmp -> %r" % r[:120], flush=True)
    return r
tests = [("d1.elf", 0x41e748a30, 0x10000), ("d2.elf", 0x41c00000, 0x100000),
         ("d3.elf", 0x41c00000, 0x1000000), ("d4.elf", 0x41c00000, 0x4000000)]
for name, base, size in tests:
    r = h("dump-guest-memory %s 0x%x 0x%x" % (name, base, size))
    fp = work / name
    ok = fp.exists() and fp.stat().st_size > 0x2000
    if ok:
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
        sample = b""
        for paddr, filesz, off in segs:
            if paddr <= 0x41e748a30 < paddr + filesz:
                sample = b[off + (0x41e748a30 - paddr):off + (0x41e748a30 - paddr) + 16]
        print("%s size=%d segs=%s sample=%s" % (name, len(b), [(hex(a), hex(z)) for a, z, _ in segs], sample.hex(" ")), flush=True)
    else:
        print("%s FAILED" % name, flush=True)
q.cmd("quit")
proc.terminate()
print("DONE", flush=True)

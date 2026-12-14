#!/usr/bin/env python3
import os, struct, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP
QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
E = Path("/home/<user>/emus5m2x"); LENS = Path("/home/<user>/emu-lens")
out = Path("/home/<user>/emu-power/runs/arri-pm-%s" % time.strftime('%H%M%S')); out.mkdir(parents=True, exist_ok=True)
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
print("boot done %.1fs" % (time.monotonic() - t0), flush=True)
time.sleep(8)
def h(line):
    r = q.cmd("human-monitor-command", **{"command-line": line})
    return r
print("xp:", h("xp /8wx 0x41e748a30"), flush=True)
print("pm1:", h("pmemsave 0x41e748a30 0x80 t_small.bin"), flush=True)
time.sleep(1)
f = work / "t_small.bin"
print("t_small:", f.stat().st_size if f.exists() else -1, (f.read_bytes()[:32].hex(" ") if f.exists() else ""), flush=True)
print("dump-guest-memory range:", h("dump-guest-memory mem.elf 0x41e748a30 0x1000"), flush=True)
time.sleep(2)
fe = work / "mem.elf"
if fe.exists():
    b = fe.read_bytes()
    print("mem.elf size", len(b), flush=True)
    print("head:", b[:16].hex(" "), flush=True)
    # parse ELF64 program headers to find data offset
    if b[:4] == b"\x7fELF":
        phoff = struct.unpack_from("<Q", b, 0x20)[0]
        phentsize = struct.unpack_from("<H", b, 0x36)[0]
        phnum = struct.unpack_from("<H", b, 0x38)[0]
        for i in range(phnum):
            o = phoff + i * phentsize
            p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", b, o)
            if p_type == 1:
                print("PT_LOAD off=%#x paddr=%#x filesz=%#x" % (p_offset, p_paddr, p_filesz), flush=True)
                seg = b[p_offset:p_offset + 64]
                print("data head:", seg.hex(" "), flush=True)
q.cmd("quit")
proc.terminate()
print("DONE", flush=True)

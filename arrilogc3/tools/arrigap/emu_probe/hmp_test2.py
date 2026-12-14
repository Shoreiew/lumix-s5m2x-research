#!/usr/bin/env python3
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
work = Path(tempfile.mkdtemp(prefix="hmptest2-")); qmp = work / "q"
env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
qemu = [QEMU, "-M", "s5m2", "-m", "4041M", "-smp", "1", "-display", "none",
        "-serial", "none", "-monitor", "none", "-S", "-no-reboot",
        "-qmp", f"unix:{qmp},server=on,wait=off"]
p = subprocess.Popen(qemu, cwd=str(work), env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
s = socket.socket(socket.AF_UNIX)
for _ in range(200):
    try:
        s.connect(str(qmp)); break
    except OSError:
        time.sleep(.05)
f = s.makefile("rwb"); f.readline()
f.write(b'{"execute":"qmp_capabilities"}\n'); f.flush(); print("caps", json.loads(f.readline()))
def raw(line):
    f.write(line.encode()+b"\n"); f.flush()
    return json.loads(f.readline())
tests = [
    'pmemsave 0x40000000 4096 t1.bin',
    'pmemsave 0x40000000 4096 "t2.bin"',
    'pmemsave 0x40000000 0x1000 t3.bin',
    'pmemsave 0x40000000 0x1000 ./t4.bin',
    'pmemsave 1073741824 4096 t5.bin',
    'pmemsave 0x40000000 4096 /tmp/t6.bin',
    'memsave 0x40000000 4096 t7.bin',
]
for t in tests:
    r = raw(json.dumps({"execute": "human-monitor-command", "arguments": {"command-line": t}}))
    print(t, "->", json.dumps(r)[:200])
time.sleep(1)
print("cwd files:", [x.name for x in work.iterdir()])
for pth in [work/"t1.bin", work/"t2.bin", work/"t3.bin", work/"t4.bin", work/"t5.bin", work/"t7.bin", Path("/tmp/t6.bin")]:
    try:
        print(pth, pth.stat().st_size)
    except Exception:
        print(pth, "MISSING")
p.terminate()

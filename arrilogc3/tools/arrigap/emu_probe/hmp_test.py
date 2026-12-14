#!/usr/bin/env python3
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, "/home/<user>/emu-power")
from power_run import QMP
QEMU = "/home/<user>/emu-power/qemu-build/build/qemu-system-aarch64"
work = Path(tempfile.mkdtemp(prefix="hmptest-")); qmp = work / "q"
env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
qemu = [QEMU, "-M", "s5m2", "-m", "4041M", "-smp", "1", "-display", "none",
        "-serial", "none", "-monitor", "none", "-S", "-no-reboot",
        "-qmp", f"unix:{qmp},server=on,wait=off"]
p = subprocess.Popen(qemu, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
s = socket.socket(socket.AF_UNIX)
for _ in range(200):
    try:
        s.connect(str(qmp)); break
    except OSError:
        time.sleep(.05)
f = s.makefile("rwb"); f.readline()
f.write(b'{"execute":"qmp_capabilities"}\n'); f.flush(); f.readline()
def raw(line):
    f.write(line.encode()+b"\n"); f.flush()
    return json.loads(f.readline())
print("caps:", raw('{"execute":"qmp_capabilities"}'))
for cmd in ['{"execute":"human-monitor-command","arguments":{"command-line":"info version"}}',
            '{"execute":"human-monitor-command","arguments":{"command-line":"pmemsave 0x40000000 4096 /tmp/hmptest.bin"}}',
            '{"execute":"human-monitor-command","arguments":{"command-line":"pmemsave 0x40000000 0x1000 /tmp/hmptest2.bin"}}',
            '{"execute":"human-monitor-command","arguments":{"command-line":"dump-guest-memory /tmp/hmptest3.elf"}}']:
    r = raw(cmd)
    print(cmd[:60], "->", json.dumps(r)[:300])
time.sleep(1)
for pth in ["/tmp/hmptest.bin", "/tmp/hmptest2.bin", "/tmp/hmptest3.elf"]:
    try:
        print(pth, Path(pth).stat().st_size)
    except Exception as e:
        print(pth, "MISSING", e)
p.terminate()

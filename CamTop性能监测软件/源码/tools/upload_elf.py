#!/usr/bin/env python3
"""Upload a small static ELF to the camera console /tmp via base64 + openssl.
usage: upload_elf.py <local-elf> [remote-name]"""
import base64, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "work" / "ctl"))
import acm

src = Path(sys.argv[1])
name = sys.argv[2] if len(sys.argv) > 2 else src.stem
data = base64.encodebytes(src.read_bytes()).decode()
lines = [l for l in data.splitlines() if l]
print("elf", src.stat().st_size, "bytes; b64 lines", len(lines))
port = acm.find_port()
if not port:
    raise SystemExit("no /dev/cu.usbmodem*")
fd = acm.open_port(port)
try:
    acm.drain(fd, quiet=0.2, hard=1.0)
    os.write(fd, ("rm -f /tmp/%s.b64 /tmp/%s; : > /tmp/%s.b64\n" % (name, name, name)).encode())
    acm.drain(fd, quiet=0.2, hard=1.0)
    for l in lines:
        os.write(fd, ("echo '%s' >> /tmp/%s.b64\n" % (l, name)).encode())
        acm.drain(fd, quiet=0.02, hard=1.0)
    cmd = ("openssl enc -base64 -d -in /tmp/%s.b64 -out /tmp/%s; chmod +x /tmp/%s; "
           "/bin/busybox wc -c /tmp/%s; rm -f /tmp/%s.b64\n" % (name, name, name, name, name))
    os.write(fd, cmd.encode())
    out = acm.drain(fd, quiet=0.4, hard=8.0)
    print(out.decode("utf-8", "replace"))
finally:
    os.close(fd)

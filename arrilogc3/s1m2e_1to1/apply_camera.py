#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S5M2X V2.7 · ARRI LogC3 == S1M2E native (1:1) · RAM-only camera apply.

SAFETY: only allowlisted RAM writes via /usr/pvc/bin/devmem3.  NEVER writes NAND,
never touches loader1 / program#0 / compress_pr / kernel.  Rollback = power cycle.

Transports:
  serial : USB-C root console (macOS /dev/cu.usbmodem*), Spanish-locale camera.
  tcp    : QEMU serial chardev socket (127.0.0.1:7020), English-locale emulator.

Typical camera sequence (read the runbook first):
  python3 apply_camera.py --probe                 # read-only preflight
  python3 apply_camera.py --apply-ui              # Stage A: UI 20 items
  python3 apply_camera.py --apply-data            # Stage B: rec27/28 + CC10 + TDL id9
  python3 apply_camera.py --arm-select            # wait for ARRI highlight -> write E0C
  (navigate: Standard <- MY4 <- MY3 <- MY2 <- MY1 <- ARRI LogC3; press SET)
  python3 apply_camera.py --verify                # read back what is present
"""
import argparse, glob, hashlib, json, os, re, select, socket, struct, sys, termios, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
MAN = json.loads((HERE / "manifest.json").read_text())
DEVMEM = "/usr/pvc/bin/devmem3"

# ---------------- Stage A (unchanged, proven on camera 2026-12-15) ----------------
PRED = [(0x41CB45400, 0x11CFA8D10, 0x11CBD3660), (0x41CB45408, 0x11CFA8AE0, 0x11CBD3660)]
TITLE_INSN_PA = 0x41F01E098
TITLE_INSN_ORIG = 0x39787000F947B681
TITLE_INSN_NEW  = 0x39789C00F947B681
TITLE_STR_PA_ES = 0x4239F4C98   # camera (Spanish) sid3221 resolved string
TITLE_STR_ES_ORIG = [0x0065006B0069004C, 0x0030003000310032, 0x0047004C00480028, 0x29]
TITLE_STR_PA_EN = 0x423A11688   # QEMU English string
TITLE_STR_NEW = [0x0049005200520041, 0x0067006F004C0020, 0x0000000000330043, 0]
T1 = 0x40F9EBC80
T2 = 0x40F9EBE60
T1_CODES = {15:0x0a,16:0x23,17:0x0c,18:0x22,19:0x24,22:0x27,23:0x28,24:0x29,28:0x2d}
T2_CODES = {15:0x0a,16:0x0c,17:0x22}
# flags to write (camera-verified baseline; all other entries stay as-is)
T1_FLAG_WRITES = [(15,0),(16,0),(17,4),(18,0),(23,0),(24,0),(25,0),(26,0),(27,0),(28,0)]
T2_FLAG_WRITES = [(15,0),(16,4),(17,0)]

# ---------------- Stage B (A7 minimal data set: SET54 only) ----------------
# rec27/rec28 = gamma set54 (unique to new ARRI slot); variantC = official rec89 X/Y, Y+95.
# rec0/rec1/rec103/rec104 are deliberately NOT touched.
B_REGIONS = [
    ("rec27", 0x41E744790, "rec27_logc3_ped0.bin", 208, "fda6ed98c15188a2"),
    ("rec28", 0x41E744860, "rec28_logc3_ped0.bin", 208, "fda6ed98c15188a2"),
    ("cc10",  0x41E74C168, "cc_record10_logc3.bin", 1060, "e828e570d5cadee1"),
    ("tdl",   0x41E9018F0, "tdl_combined.bin", 58960, "4f81004c24d8e9d2"),
]
TDL_HEAD_Q = 0x0000462900000000
TDL_TAIL_ADDR = 0x41E90FF30       # aligned; contains TDL +0xE640..+0xE648
TDL_TAIL_Q = 0x001DE105001B8FB2   # bytes b2 8f 1b 00 05 e1 1d 00

class Link:
    def __init__(self, kind, port=None, host="127.0.0.1", tcp=7020, timeout=12):
        self.kind = kind; self.timeout = timeout; self.seq = 0
        if kind == "serial":
            self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            attrs = termios.tcgetattr(self.fd); attrs[3] = 0
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        else:
            self.sock = socket.create_connection((host, tcp), 5); self.sock.settimeout(1)
    def close(self):
        try:
            if self.kind == "serial": os.close(self.fd)
            else: self.sock.close()
        except Exception: pass
    def run(self, cmd, timeout=None):
        timeout = timeout or self.timeout; self.seq += 1
        mark = "===M%d===" % self.seq
        payload = f"echo {mark}; {cmd}; echo {mark}_DONE"
        buf = b""; t0 = time.time()
        if self.kind == "serial":
            while True:
                r, _, _ = select.select([self.fd], [], [], 0.05)
                if not r: break
                try: os.read(self.fd, 4096)
                except OSError: break
            def _w(data):
                mv = memoryview(data)
                while mv:
                    try:
                        n = os.write(self.fd, mv); mv = mv[n:]
                    except BlockingIOError:
                        select.select([], [self.fd], [], 0.5)
            _w(b"echo ===BEGIN===\r")
            _w((payload + "\r").encode())
            _w(b"echo ===END===\r")
            deadline = time.time() + timeout
            while time.time() < deadline:
                r, _, _ = select.select([self.fd], [], [], 0.2)
                if r:
                    try: buf += os.read(self.fd, 65536)
                    except OSError: break
                if b"===END===" in buf and mark.encode() in buf: break
            return buf.decode("utf-8", "replace")
        else:
            self.sock.sendall((payload + "\n").encode())
            deadline = time.time() + timeout
            done_re = re.compile(rb"(?m)^\s*" + re.escape(mark.encode()) + rb"_DONE\r?\s*$")
            while time.time() < deadline:
                try: d = self.sock.recv(65536)
                except socket.timeout: continue
                if not d: break
                buf += d
                # wait for marker on its own line: the echoed command line also contains it
                if done_re.search(buf): break
            return buf.decode("utf-8", "replace")
    def rd_q(self, pa):
        out = self.run(f"{DEVMEM} {pa:#x} w", 8)
        m = re.search(r":\s*(0x[0-9a-fA-F]+)", out)
        return int(m.group(1), 16) if m else None
    def rd_b(self, pa):
        out = self.run(f"{DEVMEM} {pa:#x} b", 8)
        m = re.search(r":\s*(0x[0-9a-fA-F]+)", out)
        return int(m.group(1), 16) if m else None
    def wr_q(self, pa, val):
        return self.run(f"{DEVMEM} {pa:#x} w {val:#018x}", 10)
    def wr_b(self, pa, val):
        return self.run(f"{DEVMEM} {pa:#x} b 0x{val:02x}", 10)

def sha16(b): return hashlib.sha256(b).hexdigest()[:16]

def pick_title(link):
    for ta, exp in ((TITLE_STR_PA_ES, TITLE_STR_ES_ORIG), (TITLE_STR_PA_EN, None)):
        vals = [link.rd_q(ta + i*8) for i in range(4)]
        exp = TITLE_STR_ES_ORIG   # QEMU English and camera Spanish both read "Like2100(HLG)" (4 qwords)
        if vals == exp:
            return ta, exp, "es" if ta == TITLE_STR_PA_ES else "en"
    return None, None, None

def preflight_ui(link):
    ok = True
    def chk(name, got, exp):
        nonlocal ok
        good = got == exp; ok = ok and good
        print(f"{'OK ' if good else 'BAD'} {name}: {hex(got) if got is not None else None} expect {hex(exp)}")
    for pa, orig, new in PRED: chk(f"pred {pa:#x}", link.rd_q(pa), orig)
    chk("title insn", link.rd_q(TITLE_INSN_PA), TITLE_INSN_ORIG)
    ta, exp, loc = pick_title(link)
    if not ta:
        print("BAD title string at both ES/EN addresses"); ok = False
    else:
        print(f"title locale = {loc} PA={ta:#x}")
    for base, codes, tag in ((T1, T1_CODES, "T1"), (T2, T2_CODES, "T2")):
        for k, e in codes.items():
            got = link.rd_b(base + k*16)
            chk(f"{tag}[{k}] code", got, e)
    return ok, ta, loc

def apply_ui(link):
    ok, ta, loc = preflight_ui(link)
    if not ok:
        print("UI PREFLIGHT MISMATCH - no writes"); return False
    cmds = []
    for pa, orig, new in PRED: cmds.append(f"{DEVMEM} {pa:#x} w {new:#018x}")
    cmds.append(f"{DEVMEM} {TITLE_INSN_PA:#x} w {TITLE_INSN_NEW:#018x}")
    for i, v in enumerate(TITLE_STR_NEW): cmds.append(f"{DEVMEM} {ta+i*8:#x} w {v:#018x}")
    for k, flag in T1_FLAG_WRITES: cmds.append(f"{DEVMEM} {T1+k*16+2:#x} b 0x{flag:02x}")
    for k, flag in T2_FLAG_WRITES: cmds.append(f"{DEVMEM} {T2+k*16+2:#x} b 0x{flag:02x}")
    print("writing Stage A:", len(cmds), "commands")
    send_cmds(link, cmds)
    time.sleep(.4); ok = True
    for pa, _, new in PRED:
        g = link.rd_q(pa); good = g == new; ok &= good; print(f"RB {'OK' if good else 'BAD'} pred {pa:#x} = {g}")
    g = link.rd_q(TITLE_INSN_PA); good = g == TITLE_INSN_NEW; ok &= good; print(f"RB {'OK' if good else 'BAD'} title insn = {hex(g) if g else g}")
    v = [link.rd_q(ta+i*8) for i in range(4)]; good = v == TITLE_STR_NEW; ok &= good; print(f"RB {'OK' if good else 'BAD'} title string = {'ARRI LogC3' if good else v}")
    for base, writes, tag in ((T1,T1_FLAG_WRITES,"T1"),(T2,T2_FLAG_WRITES,"T2")):
        for k, flag in writes:
            g = link.rd_b(base+k*16+2); good = g == flag; ok &= good
            if not good: print(f"RB BAD {tag}[{k}] flag={g} expect {flag}")
    print("STAGE A READBACK", "PASS" if ok else "FAIL")
    return ok

def send_cmds(link, cmds, chunk=24):
    for i in range(0, len(cmds), chunk):
        out = link.run("; ".join(cmds[i:i+chunk]), 30)
        bad = [l for l in out.splitlines() if ("not found" in l or "Invalid" in l or "error" in l.lower() or "Permission denied" in l)]
        if bad:
            print("chunk error at", i, bad[:3]); return False
        if (i // chunk) % 20 == 0: print(f"  sent {min(i+chunk,len(cmds))}/{len(cmds)}", flush=True)
    return True

def read_region(link, pa, n):
    """read n bytes as qwords (n multiple of 8); expensive -> use for small regions/sampling"""
    out = bytearray()
    for off in range(0, n, 8):
        v = link.rd_q(pa + off)
        if v is None: return None
        out += struct.pack("<Q", v)
    return bytes(out)

def preflight_data(link):
    ok = True
    # rec27/28 full read (52 q) and CC full read (133 q) are acceptable over serial/TCP.
    for name, pa, fn, n, stock_sha in B_REGIONS[:3]:
        v = read_region(link, pa, n); g = sha16(v[:n]) if v else None
        good = g == stock_sha; ok &= good
        print(f"{'OK ' if good else 'BAD'} stock {name} sha16 {g} expect {stock_sha}")
    h = link.rd_q(0x41E9018F0); t = link.rd_q(TDL_TAIL_ADDR)
    good = h == TDL_HEAD_Q and t == TDL_TAIL_Q; ok &= good
    print(f"{'OK ' if good else 'BAD'} stock TDL head={h:#x} tail={t:#x}")
    return ok

def apply_data(link, assume_stock=False):
    if not assume_stock and not preflight_data(link):
        print("DATA PREFLIGHT MISMATCH - no writes"); return False
    cmds = []
    for name, pa, fn, n, _ in B_REGIONS:
        b = (DATA / fn).read_bytes(); assert len(b) == n, (name, len(b), n)
        for off in range(0, n - 7, 8):
            cmds.append(f"{DEVMEM} {pa+off:#x} w {struct.unpack_from('<Q', b, off)[0]:#018x}")
        # tail bytes when n % 8 != 0 (CC record10: 0x424 = 1060 -> last 4 bytes)
        for off in range(n & ~7, n):
            cmds.append(f"{DEVMEM} {pa+off:#x} b 0x{b[off]:02x}")
    print("writing Stage B:", len(cmds), "cmds,", sum(n for *_, n, _ in B_REGIONS), "bytes")
    if not send_cmds(link, cmds):
        print("write error - power-cycle camera to rollback"); return False
    time.sleep(.5)
    ok = True
    for name, pa, fn, n, _ in B_REGIONS[:3]:
        v = read_region(link, pa, n); exp = (DATA/fn).read_bytes()
        good = v is not None and v[:n] == exp; ok &= good
        print(f"RB {'OK' if good else 'BAD'} {name} full sha16={sha16(v[:n]) if v else None} expect {sha16(exp)}")
    b = (DATA/"tdl_combined.bin").read_bytes(); bad = 0
    # devmem3 w aligns reads DOWN to 8B -- sample aligned qwords only; boundaries are
    # 0x4CC4 (plane0/1) and 0x9998 (plane1/2), so 0x4CC0 / 0x9990 span them.
    offs = (0, 0x4CC0, 0x4CC8, 0x9990, 0x9998, 0xE640, 0xE648)
    for off in offs:
        g = link.rd_q(0x41E9018F0 + off); e = struct.unpack_from("<Q", b, off)[0]
        if g != e: bad += 1; print(f"RB BAD TDL +{off:#x} got {g} expect {e:#x}")
    print(f"RB TDL sample: {'OK' if bad==0 else 'BAD'} ({len(offs)-bad}/{len(offs)})")
    ok &= bad == 0
    print("STAGE B READBACK", "PASS" if ok else "FAIL")
    return ok

def arm_select(link, timeout=300):
    """Poll E17 raw code.  When ARRI (0x0c) is highlighted and E0C is still 0, write E0C=0x0c (1 byte)."""
    E17_PA = 0x416093737; E0C_PA = 0x41609372C
    print("waiting for ARRI LogC3 highlight (E17==0x0c) -> write E0C=0x0c ... Ctrl-C to stop", flush=True)
    t0 = time.time(); last = None
    try:
        while time.time() - t0 < timeout:
            e17 = link.rd_b(E17_PA); e0c = link.rd_b(E0C_PA)
            if (e17, e0c) != last:
                print(f"  [{time.strftime('%H:%M:%S')}] E17={e17} E0C={e0c}", flush=True); last = (e17, e0c)
            if e17 == 0x0c and e0c == 0x00:
                link.wr_b(E0C_PA, 0x0c)
                print("  wrote E0C=0x0c (RAM only). Now press SET on the camera.", flush=True)
            time.sleep(.35)
    except KeyboardInterrupt:
        print("stopped.")
    return True

def verify_state(link):
    """read key state bytes after selection; print them."""
    for name, pa, sz in [("E0C",0x41609372C,"b"),("E1A",0x41609373A,"b"),("E17",0x416093737,"b"),("E4FF",0x41609781F,"b"),("E27(raw)",0x416093727,"b")]:
        out = link.run(f"{DEVMEM} {pa:#x} {sz}", 8); print(name, out.splitlines()[-1] if out else None)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", choices=["auto","serial","tcp"], default="auto")
    ap.add_argument("--port", default=None, help="serial port path (default: first /dev/cu.usbmodem*)")
    ap.add_argument("--tcp-port", type=int, default=7020)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--apply-ui", action="store_true")
    ap.add_argument("--apply-data", action="store_true")
    ap.add_argument("--apply-all", action="store_true")
    ap.add_argument("--arm-select", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--assume-stock", action="store_true", help="skip data preflight (for already-patched image)")
    a = ap.parse_args()
    kind = a.transport
    if kind == "auto":
        kind = "serial" if glob.glob("/dev/cu.usbmodem*") else "tcp"
    if kind == "serial":
        port = a.port or (sorted(glob.glob("/dev/cu.usbmodem*")) or [None])[0]
        if not port: print("NO CAMERA PORT"); return 2
        link = Link("serial", port=port)
    else:
        link = Link("tcp", tcp=a.tcp_port)
    try:
        if a.probe:
            ok, ta, loc = preflight_ui(link)
            if ok: ok2 = preflight_data(link)
            else: ok2 = False
            print("PROBE", "OK" if (ok and ok2) else "MISMATCH")
            return 0 if (ok and ok2) else 3
        if a.apply_all or a.apply_ui:
            if not apply_ui(link): return 4
        if a.apply_all or a.apply_data:
            if not apply_data(link, assume_stock=a.assume_stock): return 5
        if a.arm_select: arm_select(link)
        if a.verify: verify_state(link)
    finally:
        link.close()
    return 0

if __name__ == "__main__":
    sys.exit(main())

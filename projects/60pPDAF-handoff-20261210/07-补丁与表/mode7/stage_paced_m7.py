# -*- coding: utf-8 -*-
"""stage_paced_m7.py -- stage a round with 16 B / 0.3 s pacing (USB-safe).

Usage: python stage_paced_m7.py --dir work\\mode7\\round1
Writes only the loader SRAM mailbox + NEW/EXPECT buffers, verifies readback.
"""
import argparse
import struct
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

CHUNK = 16


def write_paced(cam, addr, data, pause=0.3):
    for off in range(0, len(data), CHUNK):
        cam.write_bytes(addr + off, data[off:off + CHUNK])
        time.sleep(pause)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    d = Path(a.dir)
    pay = (d / "patch_payload.bin").read_bytes()
    exp = (d / "patch_expect.bin").read_bytes()
    desc = (d / "patch_desc.bin").read_bytes()
    ndesc = len(desc) // 16
    print("dir=%s ndesc=%d payload=%d expect=%d" % (d, ndesc, len(pay), len(exp)))
    assert len(pay) == len(exp) and len(pay) <= 0x400 and 1 <= ndesc <= 8

    cam = el3warm.Cam(timeout=8000, cap48=16, logpath=str(d / "stage_paced.log"))
    try:
        if cam.read16(0x0820CC2C) == 0xFC64:
            raise SystemExit("write stub not installed (switch stock)")
        cam.write32(el3warm.MB_DONE, 0)
        cam.write32(el3warm.MB_STATUS, 0xFFFFFFFF)
        cam.write32(el3warm.MB_APPLIED, 0)
        cam.write32(el3warm.MB_SKIPPED, 0)
        cam.write32(el3warm.MB_NDESC, ndesc)
        cam.write32(el3warm.MB_FLAGS, 1)
        cam.write64(el3warm.MB_DSTMIN, 0x4_1CA36000)
        cam.write64(el3warm.MB_DSTMAX, 0x4_1CA36000 + 36_160_000)
        cam.write64(el3warm.MB_DSTMIN1, 0)
        cam.write64(el3warm.MB_DSTMAX1, 0)
        print("  writing desc %d B" % len(desc), flush=True)
        write_paced(cam, el3warm.DESC, desc)
        print("  writing new  %d B" % len(pay), flush=True)
        write_paced(cam, el3warm.NEWBUF, pay)
        print("  writing exp  %d B" % len(exp), flush=True)
        write_paced(cam, el3warm.EXPBUF, exp)
        cam.write32(el3warm.MB_REQ, 0)
        back_d = cam.read_bytes(el3warm.DESC, len(desc))
        back_n = cam.read_bytes(el3warm.NEWBUF, len(pay))
        back_e = cam.read_bytes(el3warm.EXPBUF, len(exp))
        ok = (back_d == desc and back_n == pay and back_e == exp)
        print("  readback desc/new/expect: %s" % ("OK" if ok else "MISMATCH"))
        for i in range(ndesc):
            dst, ln, off = struct.unpack_from("<QII", desc, 16 * i)
            print("  [%d] dst=0x%09X len=%3d src_off=%d" % (i, dst, ln, off))
        print("RESULT:", "STAGED" if ok else "FAIL")
        return 0 if ok else 2
    finally:
        cam.close()


if __name__ == "__main__":
    sys.exit(main())

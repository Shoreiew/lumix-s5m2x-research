# -*- coding: utf-8 -*-
"""arm_m7.py -- arm a staged batch; NDESC comes from the round's descriptor file.

Usage: python arm_m7.py --dir work\\mode7\\round1
"""
import argparse
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    d = Path(a.dir)
    desc = (d / "patch_desc.bin").read_bytes()
    ndesc = len(desc) // 16
    new = (d / "patch_payload.bin").read_bytes()
    exp = (d / "patch_expect.bin").read_bytes()
    print("dir=%s ndesc=%d payload=%d expect=%d" % (d, ndesc, len(new), len(exp)))
    for i in range(ndesc):
        dst, ln, off = struct.unpack_from("<QII", desc, 16 * i)
        print("  [%d] dst=0x%09X len=%3d src_off=%3d" % (i, dst, ln, off))

    cam = el3warm.Cam(timeout=8000, cap48=16, logpath=str(d / "arm.log"))
    try:
        before = dict(REQ=cam.read32(el3warm.MB_REQ), DONE=cam.read32(el3warm.MB_DONE),
                      NDESC=cam.read32(el3warm.MB_NDESC), FLAGS=cam.read32(el3warm.MB_FLAGS),
                      APPLIED=cam.read32(el3warm.MB_APPLIED),
                      SKIPPED=cam.read32(el3warm.MB_SKIPPED))
        print("before: " + " ".join("%s=0x%X" % kv for kv in before.items()))
        cam.write32(el3warm.MB_DONE, 0)
        cam.write32(el3warm.MB_REQ, 0)
        cam.write32(el3warm.MB_REQ, el3warm.MAGIC)
        req = cam.read32(el3warm.MB_REQ)
        nd = cam.read32(el3warm.MB_NDESC)
        fl = cam.read32(el3warm.MB_FLAGS)
        done = cam.read32(el3warm.MB_DONE)
        print("after : REQ=0x%08X NDESC=%d FLAGS=%d DONE=0x%08X" %
              (req, nd, fl, done))
        ok = (req == el3warm.MAGIC and nd == ndesc and done == 0)
        print("RESULT:", "ARMED -- take ONE photo now (or record 10 s and stop)"
              if ok else "FAIL")
        if not ok:
            print("  expected REQ=0x%08X NDESC=%d DONE=0" % (el3warm.MAGIC, ndesc))
    finally:
        cam.close()
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

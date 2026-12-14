# -*- coding: utf-8 -*-
"""recheck_m7.py -- fast pre-install recheck of the 3 critical ranges (read-only).

Reads, in the CURRENT service session:
  SDM10 192 B @0x4_1EAF9F60   == round1 expect[0:192]
  bigcfg10 0x40 @0x4_0FA6E340 == 346 bigcfg23 template
  VdOut[10] 44 B @0x4_1EAF1438 == round1 expect[197:241]
and T0[46]==7 / map[10]==0x23 / TG linebase==0x140 / switch stock.
~75 x 0x48 frames, no writes.
"""
import json
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

ROOT = Path(r"work\mode7")
BIGCFG23 = bytes.fromhex(
    "00000000010104020400d81703000001"
    "020304050607ff000000000001000000"
    "01000000010000000000d81703000706"
    "05040302010000000000000000000000")


def main():
    exp = (ROOT / "round1" / "patch_expect.bin").read_bytes()
    cam = el3warm.Cam(timeout=8000, cap48=100,
                      logpath=str(ROOT / "preflight" / "recheck.log"))
    ok = True
    try:
        sdm = cam.read48_range(0x4_1EAF9F60, 192)
        big = cam.read48_range(0x4_0FA6E340, 0x40)
        vd = cam.read48_range(0x4_1EAF1438, 44)
        t0 = int.from_bytes(cam.read48(0x4_1EAD48C8), "little")
        mp = cam.read48(0x4_1EAF0DD2)[0]
        tg = int.from_bytes(cam.read48(0x4_1EAF3B4C), "little")
        lo = cam.read16(0x0820CC2C)
        print("SDM10   == expect: %s" % (sdm == exp[:192]))
        print("bigcfg  == bigcfg23 template: %s" % (big == BIGCFG23))
        print("VdOut   == expect: %s" % (vd == exp[197:241]))
        print("T0[46]  = 0x%02X (want 7)" % t0)
        print("map[10] = 0x%02X (want 0x23)" % mp)
        print("TG lb   = 0x%X (want 0x140)" % tg)
        print("switch  = 0x%04X (want 0xFC64)" % lo)
        ok = (sdm == exp[:192] and big == BIGCFG23 and vd == exp[197:241]
              and t0 == 7 and mp == 0x23 and tg == 0x140 and lo == 0xFC64)
        if not ok:
            for name, got, want in (
                    ("SDM10", sdm, exp[:192]), ("bigcfg", big, BIGCFG23),
                    ("VdOut", vd, exp[197:241])):
                if got != want:
                    d = [i for i in range(min(len(got), len(want)))
                         if got[i] != want[i]]
                    print("  %s diff at %s" % (name, ["+0x%X" % i for i in d[:20]]))
    finally:
        cam.close()
    print("RESULT:", "PASS" if ok else "STOP")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

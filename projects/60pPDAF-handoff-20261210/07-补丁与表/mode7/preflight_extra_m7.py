# -*- coding: utf-8 -*-
"""preflight_extra_m7.py -- supplementary read-only preflight (after the main one).

Adds what the lead asked for and the main script did not cover:
  shared A 0x4_172C8CC0 first 0x4C B (full dump; type/gate/bigcfg/area)
  SDM18 geometry 0x4_1EAF9960 (must still be stock)
  TG18 0x4_1EAF37D0 (6 B = 68 02 68 02 28 0a)
  bigcfg10 vertical/CE windows: +0x160/+0x180/+0x278/+0x28C/+0x2A4/+0x2BC/
      +0x2EC/+0x304/+0x352/+0x384..+0x398  (CE LVDS init 0x10100E0 reads)
Reads only.  ~51 x 0x48 frames on top of the 114 already used (cap 190).
"""
import json
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

OUT = Path(r"work\mode7\preflight")
SHARED_A = 0x4_172C8CC0
SDM18 = 0x4_1EAF9960
TG18 = 0x4_1EAF37D0
BIG10 = 0x4_0FA6E340

CE_OFFS = [0x160, 0x180, 0x278, 0x28C, 0x2A4, 0x2BC, 0x2EC, 0x304, 0x352, 0x384]


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def main():
    cam = el3warm.Cam(timeout=8000, cap48=90,
                      logpath=str(OUT / "preflight_extra.log"))
    out = {}
    try:
        anchor = int.from_bytes(cam.read48(0x08200000), "little")
        print("0x48 anchor = 0x%08X %s" % (anchor, "OK" if anchor == 0xAA1F03E0 else "BAD"))

        a = cam.read48_range(SHARED_A, 0x4C)
        out["shared_A"] = a.hex()
        print("\nshared A 0x4_172C8CC0 first 0x4C:")
        for i in range(0, 0x4C, 16):
            q = a[i:i + 16]
            print("  +%02X  %-32s  %s" % (i, q.hex(),
                  "".join(chr(c) if 32 <= c < 127 else "." for c in q)))
        print("  fields: type=0x%X gate=0x%X bigcfg=0x%X area=0x%X "
              "u28=0x%X u2C=0x%X u30=0x%X u34=0x%X u38=0x%X u3C=0x%X u40=0x%X u44=0x%X u48=0x%X"
              % (u64(a, 0), u32(a, 8), u64(a, 0x10), u64(a, 0x20),
                 u32(a, 0x28), u32(a, 0x2C), u32(a, 0x30), u32(a, 0x34),
                 u32(a, 0x38), u32(a, 0x3C), u32(a, 0x40), u32(a, 0x44),
                 u32(a, 0x48)))

        g = dict(H_win=u16(cam.read48(SDM18 + 0x14), 0),
                 H_start=u16(cam.read48(SDM18 + 0x16), 0),
                 V_start=u16(cam.read48(SDM18 + 0x18), 0),
                 V_win=u16(cam.read48(SDM18 + 0x1A), 0),
                 H_total=u16(cam.read48(SDM18 + 0x1E), 0),
                 V_total=u16(cam.read48(SDM18 + 0x36), 0),
                 h=cam.read48(SDM18 + 0x24)[0],
                 v=cam.read48(SDM18 + 0x26)[0],
                 Hact=u16(cam.read48(SDM18 + 0x3E), 0),
                 Vact=u16(cam.read48(SDM18 + 0x40), 0))
        out["sdm18_geometry"] = g
        print("\nSDM18 0x4_1EAF9960:", " ".join("%s=%d" % kv for kv in g.items()))
        print("  expect stock: H_win=3042 H_start=10 V_start=26 V_win=1718 "
              "H_total=3052 V_total=1730 h=2 v=2 Hact=3032 Vact=1708")

        tg = cam.read48(TG18) + cam.read48(TG18 + 4)[:2]
        out["tg18"] = tg.hex()
        print("\nTG18 0x4_1EAF37D0 = %s %s" %
              (tg.hex(), "OK" if tg.hex() == "68026802280a" else "MISMATCH"))

        print("\nbigcfg10 CE-window reads (0x4_0FA6E340 + offset):")
        big = {}
        for o in CE_OFFS:
            n = 0x14 if o == 0x384 else 8
            d = cam.read48_range(BIG10 + o, n)
            big["+0x%03X" % o] = d.hex()
            print("  +0x%03X  %s" % (o, d.hex()))
        out["bigcfg10_ce_windows"] = big
        print("  (vertical candidates: look for 4082=0x0FF2 / 1352=0x0548 / "
              "1370=0x055A / 1138=0x0472 / 3414 / 4056)")
    finally:
        cam.close()

    out["n48"] = cam.n48
    print("\n0x48 frames this run: %d" % cam.n48)
    (OUT / "preflight_extra.json").write_text(
        json.dumps(out, indent=2), encoding="utf-8")
    print("saved:", OUT / "preflight_extra.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

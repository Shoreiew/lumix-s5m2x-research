# -*- coding: utf-8 -*-
"""verify_round2.py -- after round-2 trigger + warm boot, prove id change + persistence.

Checks:
  T0[46] 0x4_1EAD48C8 == 0x0A  (the id change)
  all four round-1 ranges still == NEW (DRAM survived the warm boot)
  T0[42] == 0x12, lastSDM / ims type / gate recorded
"""
import json
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

ROOT = Path(r"work\mode7")
T046 = 0x4_1EAD48C8
T042 = 0x4_1EAD48B8
LASTSDM = 0x4_0FA66970
IMSTYPE = 0x4_172C8C84
GATE = 0x4_172C8CC8


def main():
    r1 = ROOT / "round1"
    r2 = ROOT / "round2"
    pay1 = (r1 / "patch_payload.bin").read_bytes()
    desc1 = (r1 / "patch_desc.bin").read_bytes()
    pay2 = (r2 / "patch_payload.bin").read_bytes()
    desc2 = (r2 / "patch_desc.bin").read_bytes()
    print("round2: ndesc=%d payload=%s" % (len(desc2) // 16, pay2.hex()))

    cam = el3warm.Cam(timeout=8000, cap48=90, logpath=str(r2 / "verify.log"))
    out = dict(stage="round2")
    ok = True
    try:
        t0 = int.from_bytes(cam.read48(T046), "little")
        print("T0[46] = 0x%02X  want 0x0A  %s" % (t0, "OK" if t0 == 0x0A else "BAD"))
        ok &= (t0 == 0x0A)
        out["t0_46"] = t0

        print("\nround-1 ranges (must still be NEW):")
        for i in range(len(desc1) // 16):
            dst, ln, off = struct.unpack_from("<QII", desc1, 16 * i)
            got = cam.read48_range(dst, (ln + 3) & ~3)[:ln]
            want = pay1[off:off + ln]
            good = got == want
            ok &= good
            print("  [%d] 0x%09X len=%3d %s" %
                  (i, dst, ln, "OK == NEW" if good else "MISMATCH"))
            if not good:
                print("      got  %s" % got.hex())
                print("      want %s" % want.hex())
            out["piece%d" % i] = dict(dst="0x%09X" % dst, len=ln,
                                      got=got.hex(), want=want.hex(), ok=good)

        t042 = int.from_bytes(cam.read48(T042), "little")
        last = int.from_bytes(cam.read48(LASTSDM), "little")
        itype = int.from_bytes(cam.read48(IMSTYPE), "little")
        gate = int.from_bytes(cam.read48(GATE), "little")
        print("\nT0[42]   = 0x%02X (want 0x12)" % t042)
        print("lastSDM  = 0x%X (record; service mode, normal-mode run not yet)" % last)
        print("ims type = 0x%X (record; 356 steady = 0x10)" % itype)
        print("gate     = 0x%X (record; 331 = 3)" % gate)
        ok &= (t042 == 0x12)
        out.update(t0_42=t042, lastSDM=last, ims_type=itype, gate=gate)

        g = cam.read48_range(0x4_1EAF9F60, 0x48)
        geo = dict(H_win=int.from_bytes(g[0x14:0x16], "little"),
                   H_start=int.from_bytes(g[0x16:0x18], "little"),
                   V_start=int.from_bytes(g[0x18:0x1A], "little"),
                   V_win=int.from_bytes(g[0x1A:0x1C], "little"),
                   H_total=int.from_bytes(g[0x1E:0x20], "little"),
                   V_total=int.from_bytes(g[0x36:0x38], "little"),
                   h=g[0x24], v=g[0x26],
                   Hact=int.from_bytes(g[0x3E:0x40], "little"),
                   Vact=int.from_bytes(g[0x40:0x42], "little"))
        want_geo = dict(H_win=6084, H_start=20, V_start=232, V_win=1138,
                        H_total=6104, V_total=1370, h=1, v=3,
                        Hact=6064, Vact=1136)
        print("\nSDM10 after: " + " ".join("%s=%d" % kv for kv in geo.items()))
        ok &= (geo == want_geo)
        out["sdm10_geometry"] = geo
    finally:
        cam.close()

    out["result"] = "PASS" if ok else "FAIL"
    (r2 / "verify_round2.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("\nRESULT:", "PASS -- id changed to 10, all 5 pieces in DRAM"
          if ok else "FAIL -- inspect above")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

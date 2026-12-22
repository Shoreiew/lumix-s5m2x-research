# -*- coding: utf-8 -*-
"""verify_round1.py -- after round-1 trigger + warm boot, read back the 4 ranges.

Evidence: the stub's mailbox lives in loader SRAM and is gone after a power
cycle, so DONE/APPLIED are recorded only as INFO.  The real proof is that all
four descriptor ranges now equal the NEW bytes via 0x48.
T0[46] must still be 0x07 (round 2 not applied yet).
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


def main():
    d = ROOT / "round1"
    pay = (d / "patch_payload.bin").read_bytes()
    exp = (d / "patch_expect.bin").read_bytes()
    desc = (d / "patch_desc.bin").read_bytes()
    ndesc = len(desc) // 16
    print("round1: ndesc=%d payload=%d expect=%d" % (ndesc, len(pay), len(exp)))

    cam = el3warm.Cam(timeout=8000, cap48=90, logpath=str(d / "verify.log"))
    out = dict(stage="round1", ndesc=ndesc)
    ok = True
    try:
        mb = {}
        for name, addr in (("REQ", el3warm.MB_REQ), ("DONE", el3warm.MB_DONE),
                           ("STATUS", el3warm.MB_STATUS),
                           ("APPLIED", el3warm.MB_APPLIED),
                           ("SKIPPED", el3warm.MB_SKIPPED),
                           ("NDESC", el3warm.MB_NDESC)):
            try:
                mb[name] = cam.read32(addr)
            except Exception as e:
                mb[name] = "ERR:%s" % type(e).__name__
        print("mailbox (INFO; SRAM may be gone after warm boot): " +
              " ".join("%s=%s" % (k, hex(v) if isinstance(v, int) else v)
                       for k, v in mb.items()))
        out["mailbox"] = mb

        print("\n0x48 read-back:")
        for i in range(ndesc):
            dst, ln, off = struct.unpack_from("<QII", desc, 16 * i)
            got = cam.read48_range(dst, (ln + 3) & ~3)[:ln]
            want = pay[off:off + ln]
            good = got == want
            ok &= good
            print("  [%d] 0x%09X len=%3d %s" %
                  (i, dst, ln, "OK == NEW" if good else "MISMATCH"))
            if not good:
                print("      got  %s" % got.hex())
                print("      want %s" % want.hex())
                for j in range(ln):
                    if got[j] != want[j]:
                        print("      first diff +0x%X got=%02x want=%02x" %
                              (j, got[j], want[j]))
                        break
            out["piece%d" % i] = dict(dst="0x%09X" % dst, len=ln,
                                      got=got.hex(), want=want.hex(), ok=good)

        t0 = int.from_bytes(cam.read48(T046), "little")
        t042 = int.from_bytes(cam.read48(T042), "little")
        print("\nT0[46] = 0x%02X  (must still be 0x07; round 2 not applied)" % t0)
        print("T0[42] = 0x%02X  (must be 0x12)" % t042)
        ok &= (t0 == 0x07 and t042 == 0x12)
        out["t0_46"] = t0
        out["t0_42"] = t042

        # SDM10 geometry after the write (same range, print for the report)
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
        print("SDM10 after: " + " ".join("%s=%d" % kv for kv in geo.items()))
        want_geo = dict(H_win=6084, H_start=20, V_start=232, V_win=1138,
                        H_total=6104, V_total=1370, h=1, v=3,
                        Hact=6064, Vact=1136)
        print("SDM10 want : " + " ".join("%s=%d" % kv for kv in want_geo.items()))
        ok &= (geo == want_geo)
        out["sdm10_geometry"] = geo
    finally:
        cam.close()

    out["result"] = "PASS" if ok else "FAIL"
    (d / "verify_round1.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("\nRESULT:", "PASS -- round 1 is in DRAM; safe to stage round 2"
          if ok else "FAIL -- inspect above")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

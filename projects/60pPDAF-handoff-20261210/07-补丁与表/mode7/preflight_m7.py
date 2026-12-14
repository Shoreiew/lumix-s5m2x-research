# -*- coding: utf-8 -*-
"""preflight_m7.py -- read-only preflight for the 354 SDM10 seven-piece patch.

Reads 36-bit physical addresses through the service-mode 0x48 primitive.
Writes nothing to the camera.  Saves every raw read under preflight/ so the
expect files can be rebuilt if the live DRAM differs from the static image.

Checks (hard):
  0x48 anchor 0x08200000 == 0xAA1F03E0
  switch 0x0820CC2C == 0xFC64 / 0x97FF (stub not installed)
  T0[46] 0x4_1EAD48C8 == 7
  map[10] 0x4_1EAF0DD2 == 0x23
  SDM10 192 B @0x4_1EAF9F60 == round1 expect[0:192]
  TG(10,5994) linebase @0x4_1EAF3B4C == 320, HD/HD2/VD = 616/616/2600
  VdOut[10] 44 B @0x4_1EAF1438 == round1 expect[197:241]
  descriptor[slot19] 0x4_1EAFA7A8: +0x10/+0x18/+0x20 pointers
  bigcfg10 0x4_0FA6E340[0:0x40] == bigcfg23 template (+0x0A/+0x2D = 6104)
  stub slot 0x0820C300[0:32] == 0
Record-only:
  T0[42], row109.eSM, G1 site, ims type 0x4_172C8C84, shared A+8 gate
  0x4_172C8CC8, lastSDM 0x4_0FA66970
"""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

ROOT = Path(r"work\mode7")
OUT = ROOT / "preflight"

ANCHOR = 0x08200000
SWITCH = 0x0820CC2C
STUB_BASE = 0x0820C300

T046 = 0x4_1EAD48C8
T042 = 0x4_1EAD48B8
ROW109 = 0x4_1EAD64B0
G1SITE = 0x4_1D3B1118
MAP10 = 0x4_1EAF0DD2
TG10 = 0x4_1EAF3B38
SDM10 = 0x4_1EAF9F60
VD10 = 0x4_1EAF1438
DESC10 = 0x4_1EAFA7A8
BIG10 = 0x4_0FA6E340
IMSTYPE = 0x4_172C8C84
GATE = 0x4_172C8CC8
LASTSDM = 0x4_0FA66970

BIGCFG23 = bytes.fromhex(
    "00000000010104020400d81703000001"
    "020304050607ff000000000001000000"
    "01000000010000000000d81703000706"
    "05040302010000000000000000000000")


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


class Report:
    def __init__(self):
        self.rows = []
        self.hard_ok = True
        self.records = []

    def check(self, name, got, want, note=""):
        good = got == want
        self.hard_ok &= good
        self.rows.append(dict(name=name, got=got, want=want, ok=good, note=note))
        return good

    def record(self, name, value, note=""):
        self.records.append(dict(name=name, value=value, note=note))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cap48", type=int, default=260)
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    r1_exp = (ROOT / "round1" / "patch_expect.bin").read_bytes()
    r1_pay = (ROOT / "round1" / "patch_payload.bin").read_bytes()
    r2_exp = (ROOT / "round2" / "patch_expect.bin").read_bytes()
    r2_pay = (ROOT / "round2" / "patch_payload.bin").read_bytes()
    assert len(r1_exp) == 241 and len(r2_exp) == 4

    rep = Report()
    cam = el3warm.Cam(timeout=8000, cap48=a.cap48,
                      logpath=str(OUT / "preflight.log"))
    raw = {}

    def rd48(addr, n):
        return cam.read48_range(addr, (n + 3) & ~3)[:n]

    try:
        # ---- transport anchors --------------------------------------
        anchor = int.from_bytes(cam.read48(ANCHOR), "little")
        rep.check("0x48 anchor 0x08200000", anchor, 0xAA1F03E0)
        lo, hi = cam.read16(SWITCH), cam.read16(SWITCH + 2)
        rep.check("switch lo 0x0820CC2C", lo, 0xFC64)
        rep.check("switch hi 0x0820CC2E", hi, 0x97FF)

        # ---- the one variable + neighbours --------------------------
        t046 = int.from_bytes(cam.read48(T046), "little")
        rep.check("T0[46] 0x4_1EAD48C8", t046, 0x07, "07 -> 0A in round 2")
        t042 = int.from_bytes(cam.read48(T042), "little")
        rep.record("T0[42] 0x4_1EAD48B8", "0x%X" % t042, "346 = 0x12")
        row109 = int.from_bytes(cam.read48(ROW109), "little")
        rep.check("row109.eSM 0x4_1EAD64B0", row109, 46, "1080p60 row -> eSM46")
        g1 = cam.read48(G1SITE)
        rep.check("G1 site 0x4_1D3B1118", g1.hex(), "800c0054",
                  "bytes 80 0c 00 54 = b.eq 0x54000C80; stock, not NOP")

        # ---- seven pieces (read before) -----------------------------
        map_live = cam.read48(MAP10)[0]
        rep.check("map[10] 0x4_1EAF0DD2", map_live, 0x23, "23 -> 03")

        tg_live = rd48(TG10, 0x38)
        raw["tg10"] = tg_live
        tg_lb = u32(tg_live, 0x14)
        tg_hd, tg_hd2, tg_vd = u16(tg_live, 0x08), u16(tg_live, 0x0A), u16(tg_live, 0x0C)
        rep.check("TG10 linebase @+0x14", tg_lb, 320, "140 -> C8")
        rep.check("TG10 HD @+0x08", tg_hd, 616)
        rep.check("TG10 HD2 @+0x0A", tg_hd2, 616)
        rep.check("TG10 VD @+0x0C", tg_vd, 2600)
        rep.check("TG10 magic @+0x00", u32(tg_live, 0), 0x17700)

        sdm_live = rd48(SDM10, 192)
        raw["sdm10"] = sdm_live
        sdm_exp = r1_exp[0:192]
        sdm_ok = sdm_live == sdm_exp
        rep.check("SDM10 192 B == expect[0:192]", sdm_ok, True)
        if not sdm_ok:
            diffs = [i for i in range(192) if sdm_live[i] != sdm_exp[i]]
            print("  SDM10 byte diffs (%d):" % len(diffs))
            for i in diffs[:24]:
                print("    +0x%02X live=%02x expect=%02x" %
                      (i, sdm_live[i], sdm_exp[i]))
        g10 = dict(
            H_win=u16(sdm_live, 0x14), H_start=u16(sdm_live, 0x16),
            V_start=u16(sdm_live, 0x18), V_win=u16(sdm_live, 0x1A),
            H_total=u16(sdm_live, 0x1E), V_total=u16(sdm_live, 0x36),
            h=u16(sdm_live, 0x24), v=u16(sdm_live, 0x26),
            Hact=u16(sdm_live, 0x3E), Vact=u16(sdm_live, 0x40),
            cls=u16(sdm_live, 0x84), stride=u16(sdm_live, 0x88))
        print("  SDM10 live geometry:", " ".join("%s=%d" % kv for kv in g10.items()))
        print("  SDM10 stock  (expect): H_win=6084 H_start=20 V_start=30 V_win=4070 "
              "H_total=6104 V_total=4082 h=1 v=1 Hact=6064 Vact=4040 class=11 stride=3072")
        for nm, off in (("+0x08 desc", 0x08), ("+0x10", 0x10), ("+0x68 hook", 0x68),
                        ("+0x70 hook", 0x70)):
            v = u64(sdm_live, off)
            dv = u64(sdm_exp, off)
            rep.check("SDM10 %s" % nm, v, dv)
            print("    %-12s live=0x%X expect=0x%X" % (nm, v, dv))

        vd_live = rd48(VD10, 44)
        raw["vdout10"] = vd_live
        vd_exp = r1_exp[197:241]
        rep.check("VdOut[10] 44 B == expect[197:241]", vd_live == vd_exp, True)
        vals = [u32(vd_live, 4 * k) for k in range(11)]
        print("  VdOut[10] u32:", " ".join("%#x" % v for v in vals))
        for k in (0x14, 0x18, 0x24):
            rep.check("VdOut[10] +0x%02X" % k, u32(vd_live, k),
                      0x1E if k != 0x18 else 0x0FE4)
        rep.check("VdOut[10] +0x0C H_win", u32(vd_live, 0x0C), 6084)
        rep.check("VdOut[10] +0x20 H_total", u32(vd_live, 0x20), 6104)

        desc_live = rd48(DESC10, 0x40)
        raw["desc10"] = desc_live
        q = [u64(desc_live, 8 * k) for k in range(8)]
        print("  descriptor[slot19] qwords:", " ".join("%#x" % v for v in q))
        rep.check("descriptor +0x00", q[0], 0x11EAFBDD0)
        rep.check("descriptor +0x10 bigcfg", q[2], 0x10FA6E340)
        rep.check("descriptor +0x18 table", q[3], 0x11EAF3140)
        rep.check("descriptor +0x20 area", q[4], 0x11EAF3120)
        rep.record("descriptor +0x08 (runtime gate)", "0x%X" % q[1], "0/1/3")

        big_live = rd48(BIG10, 0x40)
        raw["bigcfg10"] = big_live
        big_ok = big_live == BIGCFG23
        rep.check("bigcfg10[0:0x40] == bigcfg23 template", big_ok, True,
                  "H_total 6104 in both copies")
        if not big_ok:
            print("  bigcfg10 live:", big_live.hex())
            print("  bigcfg23 tmpl:", BIGCFG23.hex())
            diffs = [i for i in range(0x40) if big_live[i] != BIGCFG23[i]]
            print("  bigcfg diffs:", ["+0x%02X" % i for i in diffs])
        h_0a = u16(big_live, 0x0A)
        h_2a = u16(big_live, 0x2A)
        h_2d = u16(big_live, 0x2D)
        rep.check("bigcfg10 +0x0A H_total", h_0a, 6104)
        # 354 says +0x2D; the live block (and 346's original) puts the second
        # copy at +0x2A.  +0x2D is 0x0700 (part of the 03 00 07 06 group).
        rep.check("bigcfg10 +0x2A H_total (354 typo: +0x2D)", h_2a, 6104)
        rep.record("bigcfg10 +0x2D", "0x%04X" % h_2d,
                   "354 said 6104 here; actually 0x0700, 6104 is at +0x2A")
        print("  bigcfg10 +0x0A=0x%04X (+0x2A=0x%04X, +0x2D=0x%04X)  first16=%s" %
              (h_0a, h_2a, h_2d, big_live[:16].hex()))

        # ---- record-only runtime state ------------------------------
        ims_type = int.from_bytes(cam.read48(IMSTYPE), "little")
        raw["ims_type_u32"] = ims_type
        rep.record("ims type 0x4_172C8C84", "0x%X" % ims_type,
                   "356: warm-boot steady = 0x10")
        gate = int.from_bytes(cam.read48(GATE), "little")
        raw["gate_u32"] = gate
        rep.record("shared A+8 gate 0x4_172C8CC8", "0x%X" % gate, "331 measured 3")
        last = int.from_bytes(cam.read48(LASTSDM), "little")
        raw["lastSDM_u32"] = last
        rep.record("lastSDM 0x4_0FA66970", "0x%X" % last,
                   "must != 10, else gate closed")
        if last == 10:
            rep.hard_ok = False
            print("  !! lastSDM == 10: the natural gate is CLOSED; switch to another")
            print("     quality mode first (report 354 7.3 R2), then re-enter.")

        # ---- stub slot ---------------------------------------------
        slot = cam.read_bytes(STUB_BASE, 32)
        raw["stub_slot"] = slot
        rep.check("stub slot 0x0820C300 32 B zero", slot, b"\x00" * 32)

    finally:
        cam.close()

    # ---- output ----------------------------------------------------
    print("\n== preflight summary ==")
    for r in rep.rows:
        got = r["got"]
        want = r["want"]
        if isinstance(got, bool):
            gs, ws = str(got), str(want)
        elif isinstance(got, bytes):
            gs, ws = got.hex(), want.hex()
        else:
            gs, ws = "0x%X" % got, "0x%X" % want
        print("  %-46s = %-10s %s%s" %
              (r["name"], gs, "OK" if r["ok"] else "MISMATCH want " + ws,
               ("  (" + r["note"] + ")") if r["note"] else ""))
    print("  -- record only --")
    for r in rep.records:
        print("  %-46s = %-10s %s" %
              (r["name"], r["value"], ("(" + r["note"] + ")") if r["note"] else ""))
    print("  0x48 frames used: %d / cap %d" % (cam.n48, a.cap48))

    # save raw
    for k, v in raw.items():
        if isinstance(v, (bytes, bytearray)):
            (OUT / (k + ".bin")).write_bytes(v)
    (OUT / "preflight.json").write_text(json.dumps(dict(
        rows=rep.rows, records=rep.records, n48=cam.n48,
        sdm10_geometry=g10,
        vdout10=[u32(vd_live, 4 * k) for k in range(11)],
        desc_qwords=[u64(desc_live, 8 * k) for k in range(8)],
        bigcfg10=big_live.hex(), tg10=tg_live.hex(),
        result="PASS" if rep.hard_ok else "STOP"), indent=2), encoding="utf-8")

    print("RESULT:", "PASS -- stock verified, ready for round 1"
          if rep.hard_ok else "STOP -- do not install, inspect mismatches above")
    return 0 if rep.hard_ok else 2


if __name__ == "__main__":
    sys.exit(main())

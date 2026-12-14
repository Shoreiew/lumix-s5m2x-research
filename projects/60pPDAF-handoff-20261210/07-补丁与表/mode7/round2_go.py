# -*- coding: utf-8 -*-
"""round2_go.py -- one-session round-2 run: quick check -> install -> stage -> arm.

Preconditions (all read-only checked): switch stock, T0[46]=7, and the four
round-1 ranges still == round-1 NEW.  Then install the 604 B stub again (a new
service session has empty SRAM), stage 4 B / 1 desc, arm.
"""
import struct
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

ROOT = Path(r"work\mode7")
STUB = Path(r"work/el3warm/stub_write_0820c300.bin")
SWITCH = 0x0820CC2C
BASE = 0x0820C300
CHUNK = 16
BIGCFG23 = bytes.fromhex(
    "00000000010104020400d81703000001"
    "020304050607ff000000000001000000"
    "01000000010000000000d81703000706"
    "05040302010000000000000000000000")


class Fail(Exception):
    pass


def check(name, got, want):
    if isinstance(got, bytes):
        good, gs, ws = got == want, got.hex(), want.hex()
    else:
        good, gs, ws = got == want, "0x%X" % got, "0x%X" % want
    print("  %-34s = %-14s %s" % (name, gs, "OK" if good else "MISMATCH want " + ws))
    if not good:
        raise Fail(name)


def write_paced(cam, addr, data, pause):
    for off in range(0, len(data), CHUNK):
        cam.write_bytes(addr + off, data[off:off + CHUNK])
        time.sleep(pause)


def main():
    r1 = ROOT / "round1"
    r2 = ROOT / "round2"
    new1 = (r1 / "patch_payload.bin").read_bytes()
    desc1 = (r1 / "patch_desc.bin").read_bytes()
    exp2 = (r2 / "patch_expect.bin").read_bytes()
    pay2 = (r2 / "patch_payload.bin").read_bytes()
    desc2 = (r2 / "patch_desc.bin").read_bytes()
    stub = STUB.read_bytes()
    assert len(exp2) == 4 and len(pay2) == 4 and len(desc2) == 16
    assert int.from_bytes(exp2, "little") == 7 and int.from_bytes(pay2, "little") == 10

    cam = el3warm.Cam(timeout=8000, cap48=120,
                      logpath=str(r2 / "go.log"))
    try:
        print("[0] quick check (read-only; light, ~13 frames)")
        check("anchor 0x08200000", int.from_bytes(cam.read48(0x08200000), "little"), 0xAA1F03E0)
        check("switch lo", cam.read16(SWITCH), 0xFC64)
        check("switch hi", cam.read16(SWITCH + 2), 0x97FF)
        check("T0[46] == 7", int.from_bytes(cam.read48(0x4_1EAD48C8), "little"), 0x07)
        check("map[10] == 0x03", cam.read48(0x4_1EAF0DD2)[0], 0x03)
        check("TG10 linebase == 200", int.from_bytes(cam.read48(0x4_1EAF3B4C), "little"), 200)
        hs = cam.read48(0x4_1EAF9F60 + 0x14)
        vv = cam.read48(0x4_1EAF9F60 + 0x18)
        hv = cam.read48(0x4_1EAF9F60 + 0x24)
        htot = cam.read48(0x4_1EAF9F60 + 0x1E)
        vtot = cam.read48(0x4_1EAF9F60 + 0x36)
        av = cam.read48(0x4_1EAF9F60 + 0x3E)
        geo = dict(H_win=int.from_bytes(hs[0:2], "little"),
                   H_start=int.from_bytes(hs[2:4], "little"),
                   V_start=int.from_bytes(vv[0:2], "little"),
                   V_win=int.from_bytes(vv[2:4], "little"),
                   h=hv[0], v=hv[2],
                   H_total=int.from_bytes(htot[0:2], "little"),
                   V_total=int.from_bytes(vtot[0:2], "little"),
                   Hact=int.from_bytes(av[0:2], "little"),
                   Vact=int.from_bytes(av[2:4], "little"))
        print("  SDM10 round1 values:", " ".join("%s=%d" % kv for kv in geo.items()))
        check("SDM10 V_start", geo["V_start"], 232)
        check("SDM10 V_win", geo["V_win"], 1138)
        check("SDM10 V_total", geo["V_total"], 1370)
        check("SDM10 v", geo["v"], 3)
        vo = cam.read48(0x4_1EAF1438 + 0x14)
        check("VdOut +0x14", int.from_bytes(vo[0:4], "little"), 232)
        vo18 = cam.read48(0x4_1EAF1438 + 0x18)
        check("VdOut +0x18", int.from_bytes(vo18[0:4], "little"), 1136)
        slot = cam.read_bytes(BASE, 604)
        print("  stub slot 604B zero:", not any(slot))
        if any(slot):
            raise Fail("stub slot not empty")

        print("\n[1] install 604 B @0x%08X" % BASE)
        for off in range(0, len(stub), CHUNK):
            part = stub[off:off + CHUNK]
            cam.write_bytes(BASE + off, part)
            if cam.read_bytes(BASE + off, len(part)) != part:
                raise Fail("stub chunk +0x%X" % off)
            print("  +0x%03X/%d" % (off + len(part), len(stub)), flush=True)
            time.sleep(0.5)
        if cam.read_bytes(BASE, len(stub)) != stub:
            raise Fail("stub full readback")
        cam.write16(SWITCH, 0xFDB5)
        check("switch after install", cam.read16(SWITCH), 0xFDB5)

        print("\n[2] stage round2: 1 desc / 4 B  (%s -> %s)" %
              (exp2.hex(), pay2.hex()))
        cam.write32(el3warm.MB_DONE, 0)
        cam.write32(el3warm.MB_STATUS, 0xFFFFFFFF)
        cam.write32(el3warm.MB_APPLIED, 0)
        cam.write32(el3warm.MB_SKIPPED, 0)
        cam.write32(el3warm.MB_NDESC, 1)
        cam.write32(el3warm.MB_FLAGS, 1)
        cam.write64(el3warm.MB_DSTMIN, 0x4_1CA36000)
        cam.write64(el3warm.MB_DSTMAX, 0x4_1CA36000 + 36_160_000)
        cam.write64(el3warm.MB_DSTMIN1, 0)
        cam.write64(el3warm.MB_DSTMAX1, 0)
        write_paced(cam, el3warm.DESC, desc2, 0.3)
        write_paced(cam, el3warm.NEWBUF, pay2, 0.3)
        write_paced(cam, el3warm.EXPBUF, exp2, 0.3)
        cam.write32(el3warm.MB_REQ, 0)
        if cam.read_bytes(el3warm.DESC, 16) != desc2:
            raise Fail("desc readback")
        if cam.read_bytes(el3warm.NEWBUF, 4) != pay2:
            raise Fail("new readback")
        if cam.read_bytes(el3warm.EXPBUF, 4) != exp2:
            raise Fail("expect readback")
        dst, ln, off = struct.unpack_from("<QII", desc2, 0)
        print("  [0] dst=0x%09X len=%d src_off=%d" % (dst, ln, off))

        print("\n[3] arm")
        cam.write32(el3warm.MB_DONE, 0)
        cam.write32(el3warm.MB_REQ, 0)
        cam.write32(el3warm.MB_REQ, el3warm.MAGIC)
        req = cam.read32(el3warm.MB_REQ)
        nd = cam.read32(el3warm.MB_NDESC)
        fl = cam.read32(el3warm.MB_FLAGS)
        done = cam.read32(el3warm.MB_DONE)
        print("  REQ=0x%08X NDESC=%d FLAGS=%d DONE=0x%08X" % (req, nd, fl, done))
        if not (req == el3warm.MAGIC and nd == 1 and fl == 1 and done == 0):
            raise Fail("arm readback")
        print("\nRESULT: ARMED -- press ONE shutter now (USB drop is expected)")
        return 0
    finally:
        cam.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print("\nRESULT: ABORT --", e)
        sys.exit(2)

# -*- coding: utf-8 -*-
"""round1_go.py -- one-session round-1 run: quick preflight -> install -> stage -> arm.

Why one session: the previous attempt died between stage and arm (service-mode
~4 min window / USB busy).  Doing everything in one Cam object removes the
reopen gap and keeps the whole sequence under ~60 s.

Read-only preflight first (79 x 0x48 frames), then:
  install 604 B stub (16 B / 0.5 s, per-chunk readback, switch 0xFC64->0xFDB5)
  stage   241 B / 4 desc (16 B / 0.3 s, full readback)
  arm     MB.REQ=0xA5A55A5A, NDESC=4, FLAGS=1
Nothing is written unless the preflight matches the recorded stock values.
"""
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
        good = got == want
        gs, ws = got.hex(), want.hex()
    else:
        good = got == want
        gs, ws = "0x%X" % got, "0x%X" % want
    print("  %-34s = %-14s %s" % (name, gs, "OK" if good else "MISMATCH want " + ws))
    if not good:
        raise Fail(name)


def write_paced(cam, addr, data, pause):
    for off in range(0, len(data), CHUNK):
        part = data[off:off + CHUNK]
        cam.write_bytes(addr + off, part)
        time.sleep(pause)


def main():
    exp = (ROOT / "round1" / "patch_expect.bin").read_bytes()
    pay = (ROOT / "round1" / "patch_payload.bin").read_bytes()
    desc = (ROOT / "round1" / "patch_desc.bin").read_bytes()
    stub = STUB.read_bytes()
    ndesc = len(desc) // 16
    assert len(exp) == 241 and len(pay) == 241 and ndesc == 4 and len(stub) == 604

    cam = el3warm.Cam(timeout=8000, cap48=120,
                      logpath=str(ROOT / "round1" / "go.log"))
    try:
        print("[0] quick preflight (read-only)")
        check("anchor 0x08200000", int.from_bytes(cam.read48(0x08200000), "little"), 0xAA1F03E0)
        check("switch lo", cam.read16(SWITCH), 0xFC64)
        check("switch hi", cam.read16(SWITCH + 2), 0x97FF)
        check("T0[46]", int.from_bytes(cam.read48(0x4_1EAD48C8), "little"), 0x07)
        check("map[10]", cam.read48(0x4_1EAF0DD2)[0], 0x23)
        check("TG10 linebase", int.from_bytes(cam.read48(0x4_1EAF3B4C), "little"), 0x140)
        check("SDM10 192B == expect", cam.read48_range(0x4_1EAF9F60, 192), exp[:192])
        check("VdOut10 44B == expect", cam.read48_range(0x4_1EAF1438, 44), exp[197:241])
        check("bigcfg10 0x40 == template", cam.read48_range(0x4_0FA6E340, 0x40), BIGCFG23)
        slot = cam.read_bytes(BASE, 604)
        print("  stub slot 604B zero:", not any(slot))
        if any(slot):
            raise Fail("stub slot not empty (power-cycle before install)")

        print("\n[1] install 604 B @0x%08X" % BASE)
        for off in range(0, len(stub), CHUNK):
            part = stub[off:off + CHUNK]
            cam.write_bytes(BASE + off, part)
            back = cam.read_bytes(BASE + off, len(part))
            if back != part:
                raise Fail("stub chunk +0x%X readback" % off)
            print("  +0x%03X/%d" % (off + len(part), len(stub)), flush=True)
            time.sleep(0.5)
        if cam.read_bytes(BASE, len(stub)) != stub:
            raise Fail("stub full readback")
        cam.write16(SWITCH, 0xFDB5)
        check("switch after install", cam.read16(SWITCH), 0xFDB5)
        check("switch hi after install", cam.read16(SWITCH + 2), 0x97FF)

        print("\n[2] stage round1: %d desc / %d B" % (ndesc, len(pay)))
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
        write_paced(cam, el3warm.DESC, desc, 0.3)
        write_paced(cam, el3warm.NEWBUF, pay, 0.3)
        write_paced(cam, el3warm.EXPBUF, exp, 0.3)
        cam.write32(el3warm.MB_REQ, 0)
        if cam.read_bytes(el3warm.DESC, len(desc)) != desc:
            raise Fail("desc readback")
        if cam.read_bytes(el3warm.NEWBUF, len(pay)) != pay:
            raise Fail("new readback")
        if cam.read_bytes(el3warm.EXPBUF, len(exp)) != exp:
            raise Fail("expect readback")
        for i in range(ndesc):
            dst, ln, off = __import__("struct").unpack_from("<QII", desc, 16 * i)
            print("  [%d] dst=0x%09X len=%3d src_off=%3d" % (i, dst, ln, off))
        print("  readback: desc/new/expect all OK", flush=True)

        print("\n[3] arm")
        cam.write32(el3warm.MB_DONE, 0)
        cam.write32(el3warm.MB_REQ, 0)
        cam.write32(el3warm.MB_REQ, el3warm.MAGIC)
        req = cam.read32(el3warm.MB_REQ)
        nd = cam.read32(el3warm.MB_NDESC)
        fl = cam.read32(el3warm.MB_FLAGS)
        done = cam.read32(el3warm.MB_DONE)
        print("  REQ=0x%08X NDESC=%d FLAGS=%d DONE=0x%08X" % (req, nd, fl, done))
        if not (req == el3warm.MAGIC and nd == ndesc and fl == 1 and done == 0):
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

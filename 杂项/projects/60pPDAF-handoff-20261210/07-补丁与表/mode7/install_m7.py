#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_t046.py -- resumable 604 B stub install (16 B / 0.5 s), auto-reconnect.

Same channel as 331/339: stub_write_0820c300.bin, switch 0xFC64 -> 0xFDB5.
"""
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402

STUB = Path(r"work/el3warm/stub_write_0820c300.bin")
OUT = Path(r"work\mode7")
SWITCH = 0x0820CC2C
CHUNK = 16
PAUSE = 0.5


def open_cam():
    return el3warm.Cam(timeout=5000, cap48=8, logpath=str(OUT / "install.log"))


def main():
    stub = STUB.read_bytes()
    info = json.loads(STUB.with_suffix(".json").read_text(encoding="utf-8-sig"))
    base = int(info["base"], 16)
    new_lo = int(info["switch"]["new_lo"], 16)
    print("stub %d B base=0x%X sha256=%s" %
          (len(stub), base, info["sha256"][:16]), flush=True)
    for attempt in range(1, 7):
        cam = None
        try:
            cam = open_cam()
            lo, hi = cam.read16(SWITCH), cam.read16(SWITCH + 2)
            print("[try %d] switch 0x%04X 0x%04X" % (attempt, lo, hi), flush=True)
            if (lo, hi) == (new_lo, 0x97FF):
                print("RESULT: PASS (already installed)")
                return 0
            if (lo, hi) != (0xFC64, 0x97FF):
                print("RESULT: ABORT switch not stock")
                return 2
            have = cam.read_bytes(base, len(stub))
            if have == stub:
                print("stub already complete")
            else:
                first = next(i for i in range(len(stub)) if have[i] != stub[i])
                start = first & ~0xF
                print("[try %d] first mismatch +0x%X -> resume +0x%X" %
                      (attempt, first, start), flush=True)
                for off in range(start, len(stub), CHUNK):
                    part = stub[off:off + CHUNK]
                    addr = base + off
                    cam.write_bytes(addr, part)
                    back = cam.read_bytes(addr, len(part))
                    if back != part:
                        bad = next(i for i in range(len(part))
                                   if back[i] != part[i])
                        print("RESULT: MISMATCH +0x%X" % (off + bad))
                        return 3
                    print("  +0x%03X/%d" % (off + len(part), len(stub)), flush=True)
                    time.sleep(PAUSE)
            back = cam.read_bytes(base, len(stub))
            if back != stub:
                print("  full readback mismatch; retry")
                cam.close()
                time.sleep(0.5)
                continue
            print("stub readback: OK (%d B)" % len(stub))
            cam.write16(SWITCH, new_lo)
            lo2, hi2 = cam.read16(SWITCH), cam.read16(SWITCH + 2)
            print("switch now   : 0x%04X 0x%04X  (bl 0x%X)" % (lo2, hi2, base))
            ok = (lo2, hi2) == (new_lo, 0x97FF)
            print("RESULT:", "PASS" if ok else "FAIL")
            return 0 if ok else 2
        except Exception as e:
            print("[try %d] link error: %s: %s" % (attempt, type(e).__name__, e),
                  flush=True)
            if cam is not None:
                try:
                    cam.close()
                except Exception:
                    pass
            time.sleep(0.5)
    print("RESULT: GAVE UP after retries")
    return 9


if __name__ == "__main__":
    sys.exit(main())


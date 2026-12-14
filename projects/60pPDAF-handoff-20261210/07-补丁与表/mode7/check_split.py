# -*- coding: utf-8 -*-
"""check_split.py -- independent byte check of the two-round artifacts.

Does not import split_and_check.py.  Reads only:
  compress_pr_app.bin, m7_*.bin, round{1,2}/patch_*.bin
Checks per round: ndesc, sum(len), desc targets/lengths, expect == firmware at
dst, new != expect, payload slice == desc slice, src_off within payload.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FW = Path(r"work/compress_pr_app.bin")
ROOT = Path(r"work\mode7")
BASE = 0x11CA36000
PAD = 0x300000000


def main():
    D = FW.read_bytes()
    m7_pay = (ROOT / "m7_payload.bin").read_bytes()
    m7_exp = (ROOT / "m7_expect.bin").read_bytes()
    m7_desc = (ROOT / "m7_desc.bin").read_bytes()

    ok_all = True
    for tag, want_n in (("round1", 4), ("round2", 1)):
        d = ROOT / tag
        pay = (d / "patch_payload.bin").read_bytes()
        exp = (d / "patch_expect.bin").read_bytes()
        desc = (d / "patch_desc.bin").read_bytes()
        n = len(desc) // 16
        print("== %s: ndesc=%d payload=%d expect=%d ==" % (tag, n, len(pay), len(exp)))
        ok = (n == want_n) and (len(desc) % 16 == 0) and (len(pay) == len(exp))
        total = 0
        for i in range(n):
            dst, ln, off = struct.unpack_from("<QII", desc, 16 * i)
            f = dst - PAD - BASE
            static = D[f:f + ln]
            e = exp[off:off + ln]
            p = pay[off:off + ln]
            c1 = (e == static)
            c2 = (p != e)
            c3 = (0 <= f < len(D)) and (f + ln <= len(D))
            c4 = (off + ln <= len(pay))
            good = c1 and c2 and c3 and c4
            ok &= good
            total += ln
            print("  [%d] dst=0x%09X file=%#08x len=%3d off=%3d "
                  "expect==fw:%s new!=expect:%s inrange:%s" %
                  (i, dst, f, ln, off, c1, c2, c3))
            if not good:
                print("      got_exp=%s got_pay=%s fw=%s" %
                      (e.hex(), p.hex(), static.hex()))
        c5 = (total == len(pay))
        ok &= c5
        print("  sum(len)=%d payload=%d %s" % (total, len(pay), "OK" if c5 else "BAD"))
        sha = lambda b: hashlib.sha256(b).hexdigest()
        meta = json.loads((d / ("m7_%s.json" % tag)).read_text(encoding="utf-8"))
        c6 = (meta["payload_sha256"] == sha(pay)
              and meta["expect_sha256"] == sha(exp)
              and meta["desc_sha256"] == sha(desc))
        ok &= c6
        print("  json hashes match: %s" % c6)
        print("  payload sha256 %s" % sha(pay))
        print("  expect  sha256 %s" % sha(exp))
        print("  desc    sha256 %s" % sha(desc))
        ok_all &= ok
        print("  RESULT:", "PASS" if ok else "FAIL")

    # cross: rounds concatenate to the 354 five-desc batch
    r1 = (ROOT / "round1" / "patch_payload.bin").read_bytes()
    r1e = (ROOT / "round1" / "patch_expect.bin").read_bytes()
    r2 = (ROOT / "round2" / "patch_payload.bin").read_bytes()
    r2e = (ROOT / "round2" / "patch_expect.bin").read_bytes()
    c7 = (r1 + r2 == m7_pay) and (r1e + r2e == m7_exp)
    ok_all &= c7
    print("== cross: round1||round2 == m7 5-desc batch: %s" % c7)

    # round2's descriptor must be desc[4] with src_off rewritten 241 -> 0
    d4 = struct.unpack_from("<QII", m7_desc, 64)
    d2 = struct.unpack_from("<QII", (ROOT / "round2" / "patch_desc.bin").read_bytes(), 0)
    c8 = (d4[0] == d2[0] and d4[1] == d2[1] and d4[2] == 241 and d2[2] == 0)
    ok_all &= c8
    print("== round2 desc = original desc[4] with src_off 241->0: %s" % c8)

    print("FINAL:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 2


if __name__ == "__main__":
    sys.exit(main())

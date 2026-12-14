# -*- coding: utf-8 -*-
"""split_and_check.py -- split 354's 245 B / 5-desc batch into the two rounds
and verify every byte against the firmware image and the m7 artifacts.

Round 1: desc[0..3] (SDM10 192 + map 1 + TG 4 + VdOut 44 = 241 B / 4 desc)
Round 2: desc[4]   (T0[46] 4 B / 1 desc, src_off rewritten to 0)

Writes only under work/mode7/round1 and round2.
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

SPEC = [  # (name, file offset, length)
    ("SDM10_struct_16x9_h1v3", 0x20C3F60, 192),
    ("ims_map[10]_0x23_to_0x03", 0x20BADD2, 1),
    ("TG10@5994_linebase_320_to_200", 0x20BDB4C, 4),
    ("VdOut[10]_V232_Vwin1136", 0x20BB438, 44),
    ("T0[46]_7_to_10", 0x209E8C8, 4),
]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def main():
    D = FW.read_bytes()
    payload = (ROOT / "m7_payload.bin").read_bytes()
    expect = (ROOT / "m7_expect.bin").read_bytes()
    desc = (ROOT / "m7_desc.bin").read_bytes()
    man = json.loads((ROOT / "m7.json").read_text(encoding="utf-8"))

    print("m7: payload=%d expect=%d desc=%d ndesc=%d" %
          (len(payload), len(expect), len(desc), len(desc) // 16))
    assert len(payload) == len(expect) == 245
    assert len(desc) == 80
    assert sha(payload) == man["payload_sha256"]
    assert sha(expect) == man["expect_sha256"]
    assert sha(desc) == man["desc_sha256"]

    # ---- verify the 5 original descriptors and pieces ----------------
    off = 0
    for i, (name, foff, ln) in enumerate(SPEC):
        dst, dlen, doff = struct.unpack_from("<QII", desc, 16 * i)
        assert dst == foff + BASE + PAD, (i, hex(dst), hex(foff + BASE + PAD))
        assert dlen == ln, (i, dlen, ln)
        assert doff == off, (i, doff, off)
        static = D[foff:foff + ln]
        assert expect[off:off + ln] == static, "expect != firmware " + name
        assert payload[off:off + ln] != static, "new == static " + name
        print("P%d %-34s dst=0x%09X len=%3d off=%3d static==expect OK new!=old OK"
              % (i, name, dst, ln, doff))
        off += ln
    assert off == 245

    # ---- round 1: pieces 0..3 ----------------------------------------
    r1_pay = payload[:241]
    r1_exp = expect[:241]
    r1_desc = bytearray()
    o = 0
    for i in range(4):
        dst, ln, _ = struct.unpack_from("<QII", desc, 16 * i)
        r1_desc += struct.pack("<QII", dst, ln, o)
        o += ln
    assert o == 241
    assert len(r1_desc) == 64

    # ---- round 2: piece 4, source offset must be 0 -------------------
    dst4, ln4, _ = struct.unpack_from("<QII", desc, 4 * 16)
    r2_pay = payload[241:245]
    r2_exp = expect[241:245]
    r2_desc = struct.pack("<QII", dst4, ln4, 0)
    assert ln4 == 4

    for d, n in ((r1_desc, 4), (r2_desc, 1)):
        assert len(d) == 16 * n

    # every desc target inside the app window used by el3warm stage
    app = 0x4_1CA36000
    for d, n in ((r1_desc, 4), (r2_desc, 1)):
        for i in range(n):
            dd, ll, _ = struct.unpack_from("<QII", d, 16 * i)
            assert app <= dd and dd + ll <= app + 36_160_000, hex(dd)

    # ---- write --------------------------------------------------------
    out = {}
    for tag, pay, exp, dsc in (("round1", r1_pay, r1_exp, bytes(r1_desc)),
                               ("round2", r2_pay, r2_exp, r2_desc)):
        d = ROOT / tag
        d.mkdir(exist_ok=True)
        (d / "patch_payload.bin").write_bytes(pay)
        (d / "patch_expect.bin").write_bytes(exp)
        (d / "patch_desc.bin").write_bytes(dsc)
        meta = dict(tag="M7_" + tag.upper(), ndesc=len(dsc) // 16,
                    payload_len=len(pay), expect_len=len(exp),
                    payload_sha256=sha(pay), expect_sha256=sha(exp),
                    desc_sha256=sha(dsc),
                    pieces=[])
        for i in range(len(dsc) // 16):
            dd, ll, oo = struct.unpack_from("<QII", dsc, 16 * i)
            meta["pieces"].append(dict(
                idx=i, name=SPEC[i if tag == "round1" else 4][0],
                dst=hex(dd), len=ll, src_off=oo,
                old_hex=exp[oo:oo + ll].hex(), new_hex=pay[oo:oo + ll].hex()))
        (d / ("m7_%s.json" % tag)).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        out[tag] = meta
        print("\n%s: ndesc=%d payload=%dB expect=%dB" %
              (tag, meta["ndesc"], len(pay), len(exp)))
        print("  payload sha256", meta["payload_sha256"])
        print("  expect  sha256", meta["expect_sha256"])
        print("  desc    sha256", meta["desc_sha256"])
        for p in meta["pieces"]:
            print("    [%d] %-30s dst=%s len=%d src_off=%d old=%s new=%s" %
                  (p["idx"], p["name"], p["dst"], p["len"], p["src_off"],
                   p["old_hex"], p["new_hex"]))

    # ---- cross checks -------------------------------------------------
    assert r1_pay + r2_pay == payload
    assert r1_exp + r2_exp == expect
    assert int.from_bytes(r2_exp, "little") == 7
    assert int.from_bytes(r2_pay, "little") == 10

    # full-image dry apply: apply round1 then round2 in order
    img = bytearray(D)
    for tag, pay, dsc in (("round1", r1_pay, r1_desc),
                          ("round2", r2_pay, r2_desc)):
        for i in range(len(dsc) // 16):
            dd, ll, oo = struct.unpack_from("<QII", dsc, 16 * i)
            f = dd - PAD - BASE
            img[f:f + ll] = pay[oo:oo + ll]
    # final target values
    assert struct.unpack_from("<I", img, 0x209E8C8)[0] == 10
    assert img[0x20BADD2] == 0x03
    assert struct.unpack_from("<I", img, 0x20BDB4C)[0] == 200
    assert struct.unpack_from("<H", img, 0x20C3F60 + 0x18)[0] == 232
    assert struct.unpack_from("<H", img, 0x20C3F60 + 0x1A)[0] == 1138
    print("\nALL SPLIT CHECKS PASS")
    print("  round1 -> 241 B / 4 desc   round2 -> 4 B / 1 desc")
    return 0


if __name__ == "__main__":
    sys.exit(main())

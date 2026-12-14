# -*- coding: utf-8 -*-
"""verify_h0.py -- 触发 + 电源开关之后，用 0x48 回读 H0 的全部 7 段并逐字节比对。

用法：python verify_h0.py [--dir work\\mode7\\h0]
判据：7 段全部 == payload（NEW）⇒ PASS；T0[46] 应为 0x0A。
"""
import argparse
import json
import struct
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"work\el3warm")
import el3warm  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent))
    a = ap.parse_args()
    d = Path(a.dir)
    pay = (d / "patch_payload.bin").read_bytes()
    desc = (d / "patch_desc.bin").read_bytes()
    ndesc = len(desc) // 16
    print("dir=%s ndesc=%d payload=%d（%d 帧 0x48）"
          % (d, ndesc, len(pay), (len(pay) + 3) // 4))

    cam = el3warm.Cam(timeout=8000, cap48=150, logpath=str(d / "verify.log"))
    out = dict(stage="h0", ndesc=ndesc, ranges=[])
    ok = True
    try:
        print("anchor 0x48 0x08200000 = 0x%08X" % int.from_bytes(cam.read48(0x08200000), "little"))
        for i in range(ndesc):
            pa, ln, off = struct.unpack_from("<QII", desc, 16 * i)
            got = cam.read48_range(pa, ln if ln % 4 == 0 else ln + (4 - ln % 4))
            want = pay[off:off + ln]
            good = got[:ln] == want
            ok &= good
            out["ranges"].append(dict(idx=i, pa=hex(pa), len=ln, match=good,
                                      got=got[:ln].hex(),
                                      first_diff=(None if good else
                                                  next(k for k in range(ln)
                                                       if got[k] != want[k]))))
            print("  [%d] PA 0x%09X len %3d  %s" % (i, pa, ln, "OK" if good else "MISMATCH"))
            if not good:
                bad = out["ranges"][-1]["first_diff"]
                print("       first diff +0x%X: got %02x want %02x"
                      % (bad, got[bad], want[bad]))
        t046 = int.from_bytes(cam.read48(0x4_1EAD48C8), "little")
        t042 = int.from_bytes(cam.read48(0x4_1EAD48B8), "little")
        out["T046"] = hex(t046)
        out["T042"] = hex(t042)
        print("  T0[46] = 0x%02X（期望 0x0A，对应 SDM10）   T0[42] = 0x%02X（期望 0x12）"
              % (t046, t042))
        ok &= (t046 == 0x0A) and (t042 == 0x12)
    finally:
        cam.close()
    out["when"] = time.strftime("%Y-%m-%d %H:%M:%S")
    out["result"] = "PASS" if ok else "MISMATCH"
    (d / "verify_h0.json").write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print("RESULT:", out["result"])
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

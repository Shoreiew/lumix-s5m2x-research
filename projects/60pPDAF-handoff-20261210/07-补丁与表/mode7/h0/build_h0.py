# -*- coding: utf-8 -*-
"""build_h0.py -- H0 变体构建与自检（S2 的 289 B / 6 条 + 6 B TG 行切分）。

假设 H0：S2 的取景左半，可能来自 TG(10,5994) 用了 h2 模式那套行切分
         (HD/HD2/VD = 616/616/2600)。B′ 用 851/869/1882 且取景满幅。
         本补丁只改这 6 个字节（PA 0x4_1EAF3B40 / file 0x20BDB40），其余与 S2 完全一致。

输出到本目录：patch_payload.bin / patch_expect.bin / patch_desc.bin
（与 work//mode7//stage_paced_m7.py、arm_m7.py 的 --dir 约定一致）

用法：python build_h0.py
"""
import hashlib
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODE7 = HERE.parent
E1B = MODE7 / "e1b"
IMG = Path(r"work/compress_pr_app.bin")
APP_PA = 0x4_1CA36000
APP_LEN = 36_160_000

TG_HD_PA = 0x4_1EAF3B40          # TG(10,5994) 记录 +0x08（HD/HD2/VD）
TG_NEW = bytes.fromhex("530365035a07")   # 851 / 869 / 1882（与 B′ 同值）


def main():
    img = IMG.read_bytes()
    pay = bytearray(E1B.joinpath("patch_payload.bin").read_bytes())
    exp = bytearray(E1B.joinpath("patch_expect.bin").read_bytes())
    desc = bytearray(E1B.joinpath("patch_desc.bin").read_bytes())
    assert len(pay) == len(exp) == 289 and len(desc) == 96, (len(pay), len(exp), len(desc))

    fo = TG_HD_PA - APP_PA
    cur = img[fo:fo + len(TG_NEW)]
    assert cur == bytes.fromhex("6802680228 0a".replace(" ", "")), cur.hex()
    assert cur != TG_NEW

    src_off = len(pay)
    pay += TG_NEW
    exp += cur
    desc += struct.pack("<QII", TG_HD_PA, len(TG_NEW), src_off)

    HERE.joinpath("patch_payload.bin").write_bytes(bytes(pay))
    HERE.joinpath("patch_expect.bin").write_bytes(bytes(exp))
    HERE.joinpath("patch_desc.bin").write_bytes(bytes(desc))

    # ---- 自检 ----
    ndesc = len(desc) // 16
    print("H0: ndesc=%d payload=%d expect=%d" % (ndesc, len(pay), len(exp)))
    ok = True
    total = 0
    for i in range(ndesc):
        pa, ln, off = struct.unpack_from("<QII", desc, 16 * i)
        total += ln
        static = img[pa - APP_PA:pa - APP_PA + ln]
        e_ok = static == exp[off:off + ln]
        n_ok = pay[off:off + ln] != exp[off:off + ln]
        win_ok = (APP_PA <= pa) and (pa + ln <= APP_PA + APP_LEN)
        ok &= e_ok and n_ok and win_ok
        print("  [%d] PA 0x%09X len %3d off %3d  expect==img:%s new!=old:%s inWindow:%s"
              % (i, pa, ln, off, e_ok, n_ok, win_ok))
        print("       old=%s" % exp[off:off + ln].hex()[:48])
        print("       new=%s" % pay[off:off + ln].hex()[:48])
    ok &= (total == len(pay) == len(exp) == 295)
    ok &= (ndesc <= 8) and (len(pay) <= 0x400)
    print("  total=%d  ndesc<=8:%s  payload<=0x400:%s" % (total, ndesc <= 8, len(pay) <= 0x400))
    print("  sha256 payload=%s" % hashlib.sha256(pay).hexdigest())
    print("  sha256 expect =%s" % hashlib.sha256(exp).hexdigest())
    print("  sha256 desc   =%s" % hashlib.sha256(desc).hexdigest())
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""build_h1.py -- H1 变体：把显示 SDM 表的 4 个非零项 14/12/14/12 改成 10/10/10/10。

背景：e1 发现显示 enum 经 0x20A2370 这张表解析 SDM；表里非零项 =
      [4]=14, [5]=12, [6]=14, [7]=12（file 0x20A2370，u32 数组）。
      B′ 改的是 SDM14 且取景满幅，S2 改的是 SDM10 且取景半幅
      ⇒ 若取景经这张表取 SDM，把项指向已补好的 SDM10 应让取景变满。
      表项地址：file 0x20A2380（PA 0x4_1EAD8380），16 B。

前提：本补丁叠在 H0（=S2+TG851，已实测录制正常、取景仍半）之上；SDM10 已是 h1v3 16:9。

用法：python build_h1.py
"""
import hashlib
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG = Path(r"work/compress_pr_app.bin")
APP_PA = 0x4_1CA36000

PA = 0x4_1EAD8380                 # file 0x20A2380 = 表项 [4..7]
NEW = struct.pack("<4I", 10, 10, 10, 10)


def main():
    img = IMG.read_bytes()
    fo = PA - APP_PA
    old = img[fo:fo + 16]
    assert old == struct.pack("<4I", 14, 12, 14, 12), old.hex()
    desc = struct.pack("<QII", PA, 16, 0)
    HERE.joinpath("patch_payload.bin").write_bytes(NEW)
    HERE.joinpath("patch_expect.bin").write_bytes(old)
    HERE.joinpath("patch_desc.bin").write_bytes(desc)
    print("H1: 1 desc / 16 B")
    print("  PA 0x%09X  old=%s  new=%s" % (PA, old.hex(), NEW.hex()))
    print("  sha256 payload=%s" % hashlib.sha256(NEW).hexdigest())
    print("  sha256 expect =%s" % hashlib.sha256(old).hexdigest())
    print("  sha256 desc   =%s" % hashlib.sha256(desc).hexdigest())
    ok = (len(NEW) == len(old) == 16) and (APP_PA <= PA) and (PA + 16 <= APP_PA + 36_160_000)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

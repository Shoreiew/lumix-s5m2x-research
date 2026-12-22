# -*- coding: utf-8 -*-
"""build_h2.py -- H2：把 T0[42] 从 18 改成 10（4 B）。

假设 H2：取景路解析的是 eSM42（T0[42]），录制路解析 eSM46（T0[46]）。
  证据链：
   · B′ 只改 T0[42]=14（+SDM14/TG14/case14,21/ims14）→ 取景满、录制左半
   · S2 只改 T0[46]=10（+SDM10/TG10/VdOut/map10）→ 录制满、取景左半
   · 343 §2.6.1：录制路读的是 eSM46；T0[42] 是另一族（eSM42 的 46 行，含 10 行 60p 16:9 容器）
  ⇒ 若 H2 成立：S2 已把 SDM10 补成 h1v3 16:9，只要把 T0[42] 也指向 10，
    取景路就会拿到同一个 h1v3 几何，两路同时满幅。

前提：叠在 H0+H1（=S2+TG851+显示表→10）之上；DRAM 已含 SDM10 h1v3、map[10]=03、T0[46]=0x0A。

用法：python build_h2.py
"""
import hashlib
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG = Path(r"work/compress_pr_app.bin")
APP_PA = 0x4_1CA36000

PA = 0x4_1EAD48B8            # T0[42]（file 0x209E8B8）
NEW = struct.pack("<I", 10)  # 原厂 18


def main():
    img = IMG.read_bytes()
    old = img[PA - APP_PA:PA - APP_PA + 4]
    assert old == struct.pack("<I", 18), old.hex()
    desc = struct.pack("<QII", PA, 4, 0)
    HERE.joinpath("patch_payload.bin").write_bytes(NEW)
    HERE.joinpath("patch_expect.bin").write_bytes(old)
    HERE.joinpath("patch_desc.bin").write_bytes(desc)
    print("H2: 1 desc / 4 B   PA 0x%09X  old=%s -> new=%s"
          % (PA, old.hex(), NEW.hex()))
    print("  sha256 payload=%s" % hashlib.sha256(NEW).hexdigest())
    print("  sha256 expect =%s" % hashlib.sha256(old).hexdigest())
    ok = (APP_PA <= PA) and (PA + 4 <= APP_PA + 36_160_000)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

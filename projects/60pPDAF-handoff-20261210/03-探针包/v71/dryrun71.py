#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dryrun71.py -- 只读"会话预算"实测（不写相机；用于 v7.1 上机前验 0x48/CamBox 假设）

背景：
  · 240 §⑤：0x48 每会话约 190–200 次事务封顶，按 fd 重开可续（◇，非本项目实测）；
  · 385 §⑥：一次会话约 450 请求后 handler wedge；
  · v7.1 read 需要 ~1076 帧 0x48（cave 248 + 洞 784 + 环 32 + hook 7 + aux 5）。
本脚本按给定字数读洞区（默认 300 字 = 1200 B），用 CamBox 每 150 事务 fd 重开；
通过后再读 700 字；两步都过 ⇒ 全量 read 可行；若中途 wedge ⇒ 断电重进服务模式，
说明 fd 重开不能重置额度，需改"分片 + 多轮读"。

用法（相机在服务模式 04DA:2370、USB 已插）：
  .venv-mac/bin/python work/s9port/probe/v71/dryrun71.py --words 300
  .venv-mac/bin/python work/s9port/probe/v71/dryrun71.py --words 700
  .venv-mac/bin/python work/s9port/probe/v71/dryrun71.py --full   # = 1076 帧全量演练
"""
import argparse
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from sess71 import CamBox  # noqa: E402

HOLE = 0x4_1A000000
READ_BEGIN = 0x2000
READ_END = 0x2C40
CAVE = 0x4_1CA38000
CAVE_LEN = 992


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", type=int, default=300, help="本测试最多读多少个 4B 字（默认 300）")
    ap.add_argument("--limit", type=int, default=150, help="每多少次事务 fd 重开（默认 150）")
    ap.add_argument("--full", action="store_true", help="按 read_v71 全量顺序演练（cave+洞+环+aux）")
    ap.add_argument("--out", default="", help="把读到的字节写文件（默认不写）")
    a = ap.parse_args()

    cam = CamBox(limit=a.limit, pace=0.01)
    t0 = time.time()
    buf = bytearray()

    def rd(pa, n, tag):
        for x in range(pa, pa + n, 4):
            buf.extend(cam.read48(x))
        print("  %-8s %#011x +%#x  OK（累计 %d 帧，重开 %d 次）"
              % (tag, pa, n, cam.n + cam.reopens * a.limit, cam.reopens))

    try:
        if a.full:
            rd(CAVE, CAVE_LEN, "cave")
            rd(HOLE + READ_BEGIN, READ_END - READ_BEGIN, "hole")
            for i in range(16):
                rd(0x4_0FD61E18 + i * 0x96B8, 8, "ring%d" % i)
            rd(0x4_0FA66970, 4, "lastsdm")
            rd(0x4_17053F18, 16, "geom")
        else:
            rd(HOLE + READ_BEGIN, a.words * 4, "words")
        el = time.time() - t0
        print("\nRESULT: OK  frames=%d  words=%d  bytes=%d  reopens=%d  elapsed=%.1fs"
              % (len(buf) // 4, len(buf) // 4, len(buf), cam.reopens, el))
        print("  首 8B: %s" % buf[:8].hex())
        if a.out:
            Path(a.out).write_bytes(bytes(buf))
            print("  已写 %s" % a.out)
        return 0
    except Exception as e:               # noqa: BLE001
        print("\nRESULT: FAIL（疑似 wedge/超时）: %r" % (e,))
        print("  恢复：电源关→开（或拔电池）重进服务模式；本脚本未写相机。")
        return 1
    finally:
        cam.close()


if __name__ == "__main__":
    raise SystemExit(main())

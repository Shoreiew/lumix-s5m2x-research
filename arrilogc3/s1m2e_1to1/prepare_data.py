#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从公开文本表重建 S5M2X ARRI LogC3 (S1M2E 1:1) 的 5 个写入数据文件。

数据源（全在 data/，均为文本 CSV，可 diff/审计）：
  rec27_28_variantC.csv  x/y (49) —— set54 rec27/rec28 的 gamma 曲线
  tdl_id9_native_logc3.csv  3×4913 —— S1M2E 原生 LogC3 3D LUT（3 平面）
  cc_record10_logc3.csv     1060 B —— compact10 record10 的 CC0/CC2 overlay
manifest.json 记录目标 PA / 长度 / SHA-256；本脚本重建 .bin 并逐个校验。

用法：
  python3 prepare_data.py                 # 生成到 data/
  python3 prepare_data.py --out /tmp/x     # 生成到别处
"""
import argparse, csv, hashlib, json, struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
REC_HEADER = bytes.fromhex("310e0a000000000015ff0000")   # rec27/rec28 原 12 B 头（保留）

def read_csv(name):
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DATA))
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    man = json.loads((HERE / "manifest.json").read_text())
    want = man["sha256"]

    # 1) rec27 / rec28 variantC = 原 12B 头 + official LogC3 rec89 X + (Y+95)
    rows = read_csv("rec27_28_variantC.csv")
    assert [int(r["i"]) for r in rows] == list(range(49))
    xs = [int(r["x"]) for r in rows]; ys = [int(r["y"]) for r in rows]
    assert min(ys) == 95 and max(ys) == 877
    rec = REC_HEADER + struct.pack("<49H", *xs) + struct.pack("<49H", *ys)
    assert len(rec) == 208
    for name in ("rec27_logc3_ped0.bin", "rec28_logc3_ped0.bin"):
        (out / name).write_bytes(rec)

    # 2) CC record10: full 1060-byte record (only CC0/CC2 differ from stock)
    rows = read_csv("cc_record10_logc3.csv")
    bs = bytearray(1060)
    for r in rows:
        bs[int(r["offset"])] = int(r["byte"]) & 0xFF
    assert len(rows) == 1060
    (out / "cc_record10_logc3.bin").write_bytes(bytes(bs))

    # 3) TDL id9: 4913 nodes × 3 planes (21-bit units)
    rows = read_csv("tdl_id9_native_logc3.csv")
    assert [int(r["node"]) for r in rows] == list(range(4913))
    planes = [[int(r[k]) for r in rows] for k in ("p0", "p1", "p2")]
    tdl = struct.pack("<%dI" % (3 * 4913), *(planes[0] + planes[1] + planes[2]))
    assert len(tdl) == 58956
    (out / "tdl_id9_native_s1m2e_logc3.bin").write_bytes(tdl)
    (out / "tdl_combined.bin").write_bytes(tdl + b"\x00" * 4)  # 58960: 4 个原值 0 的保留字节

    ok = True
    for name, exp in want.items():
        got = hashlib.sha256((out / name).read_bytes()).hexdigest()
        good = got == exp; ok &= good
        print(("OK " if good else "BAD"), name, got[:16], "expect", exp[:16])
    print("ALL OK" if ok else "SHA MISMATCH")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())

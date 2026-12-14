#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v70.py -- v7.0「stock 30p 正对照 + h1v3 60p」只读对照探针 staging（4 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 04DA:2370 + 写桩 PASS）时才用。
⚠ 本包只读：3 个 hook b → 同一合并 cave（file 0x1C00），cave 只写 DRAM 洞
   VA 0x1_1A000000 + 0x2000..0x2310 的计数/采样区；掉电失效。

门禁（任一不符 ⇒ abort，零写入）：
  · cave_merged 现场 live ∈ {stock 全零, 本包 cave_merged.bin}；
  · hook_statpas 现场 live ∈ {stock ff0318d1, 本包 b}；
  · hook_fill_thunk 现场 live ∈ {stock 78021214, 本包 b}；
  · hook_g2_entry 现场 live ∈ {stock 020080d2, 本包 b}；
  · 洞 0x2000/0x2120/0x2200 三 magic 不得已是本包魔数（同一 boot 二次 stage 的脏数据会让判读歧义；
    需先电源周期；--allow-stale 可跳过该警告）；
  · EXP = 现场 live 值（门禁校验通过后回填）；NEW = 本包字节；
  · 回读 NEW/EXP/DESC 一致后才 ARM。
  --min（USB 不稳时）：跳过 cave 现场读（假设 stock 全零；仅首次安装/新电源周期有效），
    只读 3 个 hook；NEW/EXP/DESC 回读仍执行（--no-verify 可跳过，不推荐）。

描述符（4 ≤ 8 引擎上限；NEW=416B ≤ 0x400）：
  [0] cave_merged   dst PA 0x4_1CA37C00 len 404  （file 0x1C00，stock 全零区）
  [1] hook_statpas  dst PA 0x4_1D724E80 len 4    （file 0xCEEE80: sub sp,sp,#0x600 → b cave1）
  [2] hook_fill_thunk dst PA 0x4_1D3021B0 len 4  （file 0x8CB1B0: b 0xD4BB90 → b cave2）
  [3] hook_g2_entry dst PA 0x4_1D2D1050 len 4    （file 0x89B050: mov x2,#0 → b cave3）
两窗：窗0 0x4_10000000..0x4_30000000（本包 4 desc 全在此）；窗1(洞) 0x4_1A000000..0x4_1A004000。

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v70/stage_v70.py --plan-only   # 仅打印计划（离线）
  .venv-mac/bin/python work/s9port/probe/v70/stage_v70.py               # 4 desc 一次投送（+ARM）
  .venv-mac/bin/python work/s9port/probe/v70/stage_v70.py --min         # 最小读模式
  .venv-mac/bin/python work/s9port/probe/v70/stage_v70.py --wait-done 120

上机顺序（540 §五.2：同一 boot 只触发一种模式；必须 30p 与 60p 各一轮）：
  1) 装桩 PASS（服务模式 04DA:2370）
  2) stage_v70.py（live 门禁 → 4 desc → 回读 NEW/EXP/DESC → ARM）
  3) 同一 boot 内触发一次写桩（拍照/录 10s 落卡，DONE=0x5A5AA5A5）→ 读 DONE/STATUS/APPLIED
  4) 电源周期 → 正常模式 stock 30p 录 ≥30s → 电源周期 → 服务模式
     read_v70.py --label stock30；之后再电源周期 → 重装（或换 h1v3 包）→ 60p 录 → read --label target60
  5) read_v70.py --compare read_v70_stock30.json read_v70_target60.json
"""
import argparse
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]      # <repo>
sys.path.insert(0, str(ROOT / "work" / "ctl"))
sys.path.insert(0, str(ROOT / "work" / "el3warm"))

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v70.json").read_text())
CAVE = (HERE / "cave_merged.bin").read_bytes()
NEW = (HERE / "payload_new.bin").read_bytes()
DESC = (HERE / "payload_desc.bin").read_bytes()

HOLE_PA = int(META["hole"]["pa"], 16)
MAGIC_H1 = 0xE1E1
MAGIC_H2 = 0xE2E2
MAGIC_H3 = 0xE3E3
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x4000)                 # 洞窗扩到 0x4000（写面 0x2000..0x2310）
HOLE_PRE_BEGIN, HOLE_PRE_END = 0x2000, 0x2320


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


DESCS = META["stage"]["descs"]
EXPECTED_NEW = int(META["stage"]["new_total"])
DATA_MAP = {
    "cave_merged": CAVE,
    "hook_statpas": bytes.fromhex(META["hooks"]["statpas"]["new_le"]),
    "hook_fill_thunk": bytes.fromhex(META["hooks"]["fill_thunk"]["new_le"]),
    "hook_g2_entry": bytes.fromhex(META["hooks"]["g2_entry"]["new_le"]),
}


def build_plan():
    descs, new = [], bytearray()
    for d in DESCS:
        data = DATA_MAP[d["name"]]
        assert len(data) == d["len"], (d["name"], len(data), d["len"])
        assert d["src_off"] == len(new), (d["name"], d["src_off"], len(new))
        live_ok = {data.hex(), bytes.fromhex(d["prev_live_le"]).hex()}
        if d["kind"] == "cave_merged":
            live_ok.add("00" * len(data))          # stock 全零
        descs.append(dict(i=len(descs), name=d["name"], kind=d["kind"], pa=hx(d["pa"]),
                          data=data, src_off=len(new), live_ok=live_ok, gate=d["exp_gate"]))
        new += data
    NEWB = bytes(new)
    assert len(NEWB) == EXPECTED_NEW == len(NEW), (len(NEWB), EXPECTED_NEW, len(NEW))
    assert len(NEWB) <= 0x400 and len(descs) <= 8
    for d in descs:
        lo, hi = WIN0
        assert lo <= d["pa"] < hi, (d["name"], hex(d["pa"]))
    return descs, NEWB


def print_plan(descs, NEWB):
    print("=== v7.0 staging 计划（4 desc / FLAGS=1 / ARM）===")
    for d in descs:
        print("  [%d] %-16s dst PA %#011x len %4d src_off %4d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"]) for d in descs)
    print("  NEW=%dB  DESC=%s" % (len(NEWB), desc.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  cave 合并 = H1 StatPas(%dB) + H2 fill thunk(%dB) + H3 G2(%dB)，file 0x1C00 共 %dB"
          % (META["caves"]["merged"]["split"]["cave1"]["len"],
             META["caves"]["merged"]["split"]["cave2"]["len"],
             META["caves"]["merged"]["split"]["cave3"]["len"], len(CAVE)))
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 触发写桩 → 读 DONE")
    print("            → 电源周期 → stock 30p 录 ≥30s → 电源周期 → 服务模式 read --label stock30")
    print("            → 再 60p（h1v3）一轮 → read --label target60 → --compare 两份 json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--min", action="store_true",
                    help="最小读模式：跳过 cave 现场读（假设 stock 全零），只读 3 hook")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
    ap.add_argument("--allow-stale", action="store_true", help="跳过「洞已有本包 magic」警告")
    a = ap.parse_args()

    descs, NEWB = build_plan()
    print_plan(descs, NEWB)
    if a.plan_only:
        print("（--plan-only：未连接相机，零写入）")
        return 0

    import el3warm  # 延迟导入：--plan-only 不碰 USB

    def rd(cam, pa, n, tag="", tries=6):
        start = pa & ~3
        end = (pa + n + 3) & ~3
        buf = bytearray()
        x = start
        while x < end:
            for _ in range(tries):
                try:
                    buf += cam.read48(x)
                    break
                except Exception:
                    time.sleep(0.8)
            else:
                raise SystemExit("read timeout %#x %s（USB/会话问题；不是内容不一致）" % (x, tag))
            x += 4
        off = pa - start
        return bytes(buf[off:off + n])

    print("\n=== live 门禁（%s）===" % ("--min：cave 假设全零、只读 3 hook" if a.min
                                       else "默认：读 cave + 3 hook"))
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        # 0) 洞预检（本包不清洞；同一 boot 二次 stage 会留下旧 magic ⇒ 判读歧义）
        hole = rd(c, HOLE_PA + HOLE_PRE_BEGIN, HOLE_PRE_END - HOLE_PRE_BEGIN, "hole-pre")
        m1, c1 = struct.unpack_from("<II", hole, 0x2000 - HOLE_PRE_BEGIN)
        m2, c2 = struct.unpack_from("<II", hole, 0x2120 - HOLE_PRE_BEGIN)
        m3, c3 = struct.unpack_from("<II", hole, 0x2200 - HOLE_PRE_BEGIN)
        stale = ((m1 == MAGIC_H1 and c1 > 0) or (m2 == MAGIC_H2 and c2 > 0)
                 or (m3 == MAGIC_H3 and c3 > 0))
        print("  洞预检: H1 magic=%#x count=%d / H2 magic=%#x count=%d / H3 magic=%#x count=%d  %s"
              % (m1, c1, m2, c2, m3, c3,
                 "!! 已有本包数据（同一 boot 旧数据）" if stale else "OK(干净)"))
        if stale and not a.allow_stale:
            c.close()
            raise SystemExit("洞已有本包 magic ⇒ 判读会混入旧计数；请先电源周期"
                             "（或 --allow-stale 强装）")

        # 1) 目标 live 门禁（EXP=live）
        EXP = bytearray()
        for d in descs:
            if a.min and d["kind"] == "cave_merged":
                lv = bytes(len(d["data"]))
                print("  %-16s %#011x len %3dB: 假设 stock 全零（--min 不读 cave）"
                      % (d["name"], d["pa"], len(lv)))
            else:
                lv = rd(c, d["pa"], len(d["data"]), d["name"])
                if lv.hex() not in d["live_ok"]:
                    c.close()
                    raise SystemExit("门禁 FAIL：%s %#x live=%s 不在 {stock, 本包 b} ⇒ abort"
                                     % (d["name"], d["pa"], lv.hex()[:32] + "…"))
                state = ("stock（将安装）" if lv != d["data"] else "已是本包（幂等）")
                print("  %-16s %#011x len %3dB: %s" % (d["name"], d["pa"], len(lv), state))
            EXP += lv
        EXP = bytes(EXP)

        # 2) 组包 + 邮箱
        desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"])
                        for d in descs)
        assert desc == DESC, "desc 与 payload_desc.bin 不一致"
        c.write32(el3warm.MB_DONE, 0)
        c.write32(el3warm.MB_STATUS, 0)
        c.write32(el3warm.MB_APPLIED, 0)
        c.write32(el3warm.MB_SKIPPED, 0)
        c.write32(el3warm.MB_NDESC, len(descs))
        c.write32(el3warm.MB_FLAGS, 1)
        c.write64(el3warm.MB_DSTMIN, WIN0[0])
        c.write64(el3warm.MB_DSTMAX, WIN0[1])
        c.write64(el3warm.MB_DSTMIN1, WIN1[0])
        c.write64(el3warm.MB_DSTMAX1, WIN1[1])
        c.write_bytes(el3warm.DESC, desc)
        c.write_bytes(el3warm.NEWBUF, NEWB)
        c.write_bytes(el3warm.EXPBUF, EXP)
        time.sleep(0.3)
        print("--- 组包 ---")
        print("  NDESC=%d NEW=%dB 邮箱已写（EXP=live；窗1=%#x..%#x）"
              % (len(descs), len(NEWB), WIN1[0], WIN1[1]))

        # 3) 回读 NEW/EXP/DESC 一致后才 ARM
        if not a.no_verify:
            gn = rd(c, el3warm.NEWBUF, len(NEWB), "NEW")
            ge = rd(c, el3warm.EXPBUF, len(EXP), "EXP")
            gd = rd(c, el3warm.DESC, len(desc), "DESC")
            print("--- 缓冲回读 ---")
            print("  NEW: %s  EXP: %s  DESC: %s"
                  % ("OK" if gn == NEWB else "FAIL", "OK" if ge == EXP else "FAIL",
                     "OK" if gd == desc else "FAIL"))
            if gn != NEWB or ge != EXP or gd != desc:
                c.close()
                raise SystemExit("缓冲校验失败，勿触发（先查 USB/重进服务模式，勿重复 stage）")
        else:
            print("（--no-verify 跳过缓冲回读）")

        # 4) ARM
        c.write32(el3warm.MB_REQ, 0)
        time.sleep(0.2)
        c.write32(el3warm.MB_REQ, el3warm.MAGIC)
        time.sleep(0.2)
        req = c.read32(el3warm.MB_REQ)
        armed = req == el3warm.MAGIC
        print("--- ARM ---")
        print("  REQ=%s -> %s" % (hex(req), "ARMED" if armed else "ARM FAIL"))
        if not armed:
            c.close()
            raise SystemExit("ARM 失败，勿触发；重进服务模式后重试")

        if a.wait_done > 0:
            print("--- 等待 DONE（%ds，期间请触发一次拍照/录 10s）---" % a.wait_done)
            t0 = time.time()
            while time.time() - t0 < a.wait_done:
                done = c.read32(el3warm.MB_DONE)
                st_ = c.read32(el3warm.MB_STATUS)
                if done == el3warm.DONE:
                    print("  DONE=0x%08X STATUS=0x%08X APPLIED=%d SKIPPED=%d  ✅"
                          % (done, st_, c.read32(el3warm.MB_APPLIED),
                             c.read32(el3warm.MB_SKIPPED)))
                    return 0
                time.sleep(1.0)
            print("  !! %ds 内未读到 DONE（先别关机；确认触发与写桩，可重跑 --wait-done）"
                  % a.wait_done)
            return 1
        return 0
    finally:
        try:
            c.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

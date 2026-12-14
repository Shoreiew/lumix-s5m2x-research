#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v62.py -- v6.2「三时序记录对照探针」staging（3 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 04DA:2370 + EL3 写桩 PASS）时才用。
⚠ 本包只做「3 条代码 patch + 只读采样」：cave 只写洞 PA 0x4_1A000000 的
   0x1800(H8)/0x1900(H9) 区；H6 End 洞(0x1500) 由已安装的 v6.1 包写，本包不碰。
   全部是易失 DRAM 补丁，电源周期即回滚。

描述符（3 ≤ 8；NEW=264B ≤ 0x400）：
  [0] cave_v62  dst PA 0x4_1CA38E00 len 256 （file 0x2E00，stock 全零区；H8@0+H9@0x84）
  [1] hook_h8   dst PA 0x4_1D776CD0 len 4   （file 0xD4BCD0 → b cave+0）
  [2] hook_h9   dst PA 0x4_1D771514 len 4   （file 0xD3B514 → b cave+0x84）

门禁（默认模式，任一不符 ⇒ abort，零写入）：
  · cave 现场 live ∈ {stock 全零, 本包 cave_v62}；
  · 2 个 hook 现场 live ∈ {stock 原字, 本包 b}；
  · 洞 0x1800/0x1900 不得已是本包 magic（同一 boot 二次 stage 脏数据；--allow-stale 可跳）；
  · EXP = 现场 live；NEW = 本包字节；回读 NEW/EXP/DESC 一致后才 ARM。

--min 最小读模式（USB 不稳时用；信任"刚电源周期 ⇒ cave 仍是 stock 全零"）：
  · 不读 cave、不做洞预检、不回读缓冲；
  · 只读 2 个 hook 现场（4B×2）组 EXP（cave 段 EXP 用全零）→ 写邮箱 → ARM；
  · cave 若实际非零由引擎门禁拦下（DONE≠0/STATUS 非 0 即失败，本包不掩盖）。

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v62/stage_v62.py --plan-only
  .venv-mac/bin/python work/s9port/probe/v62/stage_v62.py --wait-done 120
  .venv-mac/bin/python work/s9port/probe/v62/stage_v62.py --min

上机顺序（SOP）：
  1) 装桩 PASS（服务模式 04DA:2370；先跑 harness/自检）
  2) stage_v62.py（或 --min）→ ARM
  3) 同一 boot 内触发一次拍照/录 10s 落卡（SMC 写桩执行；DONE=0x5A5AA5A5，
     APPLIED 应为 3）
  4) 读 DONE/STATUS/APPLIED/SKIPPED（--wait-done 可代劳）
  5) 电源周期 → 正常模式录 60p ≥30s（普通 60p 视频路径；本包只读采样）
  6) 电源周期 → 回服务模式 → read_v62.py（读 H6(0x1500)+H8(0x1800)+H9(0x1900)）
"""
import argparse
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "work" / "ctl"))
sys.path.insert(0, str(ROOT / "work" / "el3warm"))

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v62.json").read_text())


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)

C_CAVE = (HERE / "cave_v62.bin").read_bytes()
HOLE_PA = hx(META["hole"]["pa"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x2000)
MAGICS = {k: hx(META["hooks"][k]["magic"]) for k in ("H8", "H9")}
HOLES = {k: hx(META["hooks"][k]["hole"]) for k in ("H8", "H9")}
STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in ("H8", "H9")}
NEWH = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in ("H8", "H9")}


DESCS = META["stage"]["descs"]
EXPECTED_NEW = int(META["stage"]["new_total"])


def build_plan():
    data_map = {"cave_v62": C_CAVE, "hook_h8": NEWH["H8"], "hook_h9": NEWH["H9"]}
    descs, new = [], bytearray()
    for d in DESCS:
        data = data_map[d["name"]]
        assert len(data) == d["len"], (d["name"], len(data), d["len"])
        assert d["src_off"] == len(new), (d["name"], d["src_off"], len(new))
        live_ok = {data.hex()}
        if d["kind"] == "cave":
            live_ok.add("00" * len(data))                  # stock 全零
        else:
            tag = "H8" if d["name"] == "hook_h8" else "H9"
            live_ok.add(STOCK[tag].hex())                  # stock 原字
        descs.append(dict(i=len(descs), name=d["name"], kind=d["kind"], pa=hx(d["pa"]),
                          file=d["file"], data=data, src_off=len(new),
                          live_ok=live_ok, gate=d["gate"]))
        new += data
    NEW = bytes(new)
    assert len(NEW) == EXPECTED_NEW, (len(NEW), EXPECTED_NEW)
    assert len(NEW) <= 0x400 and len(descs) <= 8, (len(NEW), len(descs))
    for d in descs:
        assert WIN0[0] <= d["pa"] < WIN0[1], (d["name"], hex(d["pa"]))
    return descs, NEW


def desc_bytes(descs):
    return b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"])
                    for d in descs)


def print_plan(descs, NEW):
    print("=== v6.2 staging 计划（3 desc / NEW=%dB / FLAGS=1 / ARM）===" % len(NEW))
    for d in descs:
        print("  [%d] %-10s dst PA %#011x len %4d src_off %4d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    print("  DESC=%s" % desc_bytes(descs).hex())
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  站点：H8 fill-post file 0xD4BCD0 / H9 begin-pre file 0xD3B514；"
          "H6 End(file 0xD40758) 由已装 v6.1 提供")
    print("  上机：装桩 PASS → stage+ARM → 同 boot 触发一次拍照/录 10s → 读 DONE")
    print("        → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式 read_v62.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读")
    ap.add_argument("--allow-stale", action="store_true", help="跳过「洞已有本包 magic」警告")
    ap.add_argument("--min", action="store_true",
                    help="最小读模式：cave EXP=全零、只读 2 个 hook 现场后 ARM（USB 不稳时）")
    a = ap.parse_args()

    descs, NEW = build_plan()
    print_plan(descs, NEW)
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

    print("\n=== live 门禁（%s）===" % ("--min 最小读" if a.min else "默认全读"))
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        EXP = bytearray()
        if a.min:
            # 最小读：cave 不读（信任刚电源周期 stock 全零），只读 2 个 hook 现场
            print("  cave_v62  EXP=全零（--min 不读现场；若实际非零由写桩门禁拦下）")
            EXP += bytes(len(C_CAVE))
            for d in descs:
                if d["kind"] == "cave":
                    continue
                lv = rd(c, d["pa"], 4, d["name"])
                if lv.hex() not in d["live_ok"]:
                    raise SystemExit("门禁 FAIL：%s live=%s 不在 {stock,本包 b} ⇒ abort"
                                     % (d["name"], lv.hex()))
                print("  %-10s %#011x: %s（%s）" % (
                    d["name"], d["pa"], lv.hex(),
                    "本包 b" if lv.hex() == d["data"].hex() else "stock"))
                EXP += lv
        else:
            # 洞预检：同一 boot 二次 stage 会留旧 magic ⇒ 判读歧义
            pre = b""
            for tag in ("H8", "H9"):
                pre += rd(c, HOLE_PA + HOLES[tag], 4, "hole-" + tag)
            stale = []
            for tag, blk in zip(("H8", "H9"), (pre[0:4], pre[4:8])):
                m = struct.unpack("<I", blk)[0]
                cnt = struct.unpack("<I", rd(c, HOLE_PA + HOLES[tag] + 4, 4,
                                             "hole-cnt-" + tag))[0]
                if m == MAGICS[tag] and cnt > 0:
                    stale.append("%s magic=%#x count=%d" % (tag, m, cnt))
            print("  洞预检: %s  %s" % ("; ".join(stale) if stale else "H8/H9 magic 均无本包数据",
                                       "!! 同一 boot 旧数据" if stale else "OK(干净)"))
            if stale and not a.allow_stale:
                raise SystemExit("洞已有本包 magic ⇒ 判读会混入旧计数；请先电源周期"
                                 "（或 --allow-stale 强装）")
            for d in descs:
                lv = rd(c, d["pa"], len(d["data"]), d["name"])
                if lv.hex() not in d["live_ok"]:
                    raise SystemExit("门禁 FAIL：%s %#x live=%s 不在 {stock/本包} ⇒ abort"
                                     % (d["name"], d["pa"], lv.hex()[:32] + "…"))
                state = ("stock 全零（将安装）" if not any(lv) else
                         ("已是本包（幂等）" if lv == d["data"] else "旧内容（将替换）"))
                print("  %-10s %#011x len %3dB: %s" % (d["name"], d["pa"], len(lv), state))
                EXP += lv
        EXP = bytes(EXP)
        assert len(EXP) == len(NEW), (len(EXP), len(NEW))

        # 组包 + 邮箱
        DESC = desc_bytes(descs)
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
        c.write_bytes(el3warm.DESC, DESC)
        c.write_bytes(el3warm.NEWBUF, NEW)
        c.write_bytes(el3warm.EXPBUF, EXP)
        time.sleep(0.3)
        print("--- 组包 ---")
        print("  NDESC=%d NEW=%dB 邮箱已写（EXP=%s）"
              % (len(descs), len(NEW), "全零 cave + live hooks" if a.min else "live"))

        # 回读 NEW/EXP/DESC 一致后才 ARM（--min / --no-verify 跳过）
        if not (a.min or a.no_verify):
            gn = rd(c, el3warm.NEWBUF, len(NEW), "NEW")
            ge = rd(c, el3warm.EXPBUF, len(EXP), "EXP")
            gd = rd(c, el3warm.DESC, len(DESC), "DESC")
            print("--- 缓冲回读 --- NEW:%s EXP:%s DESC:%s"
                  % ("OK" if gn == NEW else "FAIL", "OK" if ge == EXP else "FAIL",
                     "OK" if gd == DESC else "FAIL"))
            if gn != NEW or ge != EXP or gd != DESC:
                raise SystemExit("缓冲校验失败，勿触发（先查 USB/重进服务模式，勿重复 stage）")
        else:
            print("（--min/--no-verify：跳过缓冲回读）")

        # ARM
        c.write32(el3warm.MB_REQ, 0)
        time.sleep(0.2)
        c.write32(el3warm.MB_REQ, el3warm.MAGIC)
        time.sleep(0.2)
        req = c.read32(el3warm.MB_REQ)
        armed = req == el3warm.MAGIC
        print("--- ARM ---  REQ=%s -> %s" % (hex(req), "ARMED" if armed else "ARM FAIL"))
        if not armed:
            raise SystemExit("ARM 失败，勿触发；重进服务模式后重试")

        if a.wait_done > 0:
            print("--- 等待 DONE（%ds，期间请触发一次拍照/录 10s）---" % a.wait_done)
            t0 = time.time()
            while time.time() - t0 < a.wait_done:
                done = c.read32(el3warm.MB_DONE)
                if done == el3warm.DONE:
                    st_ = c.read32(el3warm.MB_STATUS)
                    applied = c.read32(el3warm.MB_APPLIED)
                    skipped = c.read32(el3warm.MB_SKIPPED)
                    print("  DONE=0x%08X STATUS=0x%08X APPLIED=%d SKIPPED=%d  %s"
                          % (done, st_, applied, skipped,
                             "✅" if applied == len(descs) and skipped == 0 else
                             "!! APPLIED 应=%d" % len(descs)))
                    return 0 if (applied == len(descs) and skipped == 0) else 1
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

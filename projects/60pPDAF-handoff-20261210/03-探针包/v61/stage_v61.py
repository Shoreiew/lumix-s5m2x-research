#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v61.py -- v6.1「6 站点组合探针」staging（8 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + 写桩 PASS）时才用。
⚠ 本包只做「代码补丁 + 只读采样」：6 个 hook b → cave_v60(file 0x2600)+cave_new(file 0x2800)，
   cave 只写洞 PA 0x4_1A000000 + 0x1000..0x1700 的计数/采样区；掉电失效。

门禁（任一不符 ⇒ abort，零写入）：
  · cave_v60 现场 live ∈ {stock 全零, v6.0 cave_merged.bin（=本包）, 本包}；
  · cave_new 现场 live ∈ {stock 全零, 本包}；
  · 6 个 hook 现场 live ∈ {stock, 本包 b}（H1/H2 的 v6.0 旧 b 与本包相同）；
  · 洞 0x1000..0x1700 六个 magic 不得已是本包魔数（同一 boot 二次 stage 的脏数据
    会让判读歧义；需先电源周期；--allow-stale 可跳过）；
  · EXP = 现场 live 值；NEW = 本包字节；回读 NEW/EXP/DESC 一致后才 ARM。

描述符（8 ≤ 8 引擎上限；NEW=852B ≤ 0x400）：
  [0] cave_v60  dst PA 0x4_1CA38600 len 288  （file 0x2600，stock 全零区；v6.0 原样）
  [1] cave_new  dst PA 0x4_1CA38800 len 540  （file 0x2800，stock 全零区）
  [2..7] hook H1 0xCEEE80 / H2 0xCF0380 / H3 0x6312B0 / H5 0x37DCD0 / H6 0xD40758 / H7 0xCF0570

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v61/stage_v61.py --plan-only
  .venv-mac/bin/python work/s9port/probe/v61/stage_v61.py
  .venv-mac/bin/python work/s9port/probe/v61/stage_v61.py --wait-done 120

上机顺序（SOP）：
  1) 装桩 PASS（服务模式 04DA:2370）
  2) stage_v61.py（live 门禁 → 8 desc → 回读 NEW/EXP/DESC → ARM）
  3) 同一 boot 内触发一次拍照/录 10s 落卡（SMC 写桩执行，DONE=0x5A5AA5A5）
  4) 读 DONE/STATUS/APPLIED/SKIPPED（--wait-done 可代劳；APPLIED 应为 8）
  5) 电源周期 → 正常模式录 60p ≥30s（本包只读采样，不影响录制）
  6) 电源周期 → 回服务模式 → read_v61.py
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
META = json.loads((HERE / "build_v61.json").read_text())
C_V60 = (HERE / "cave_v60.bin").read_bytes()
C_NEW = (HERE / "cave_new.bin").read_bytes()

HOLE_PA = int(META["hole"]["pa"], 16)
MAGICS = {t: int(META["hooks"][t]["magic"], 16) for t in
          ("H1", "H2", "H3", "H5", "H6", "H7")}
HOLES = {t: int(META["hooks"][t]["hole"], 16) for t in MAGICS}
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x2000)
BEGIN, END = META["hole"]["read_range"]
OBS = {"H1": ("magic", "count"), "H2": ("magic", "count"), "H3": ("magic", "count"),
       "H5": ("magic", "count"), "H6": ("magic", "count"), "H7": ("magic", "count")}


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


DESCS = META["stage"]["descs"]
EXPECTED_NEW = int(META["stage"]["new_total"])


def build_plan():
    """按 json desc 顺序组包；每个 desc 现场允许值 live_ok。"""
    v60_old = None
    try:
        v60_old = (ROOT / "work" / "s9port" / "probe" / "v60" / "cave_merged.bin").read_bytes()
    except OSError:
        pass
    data_map = {
        "cave_v60": C_V60,
        "cave_new": C_NEW,
    }
    for t in ("H1", "H2", "H3", "H5", "H6", "H7"):
        key = "hook_" + t.lower()
        data_map[key] = bytes.fromhex(META["hooks"][t]["new_le"])
    descs, new = [], bytearray()
    for d in DESCS:
        data = data_map[d["name"]]
        assert len(data) == d["len"], (d["name"], len(data), d["len"])
        assert d["src_off"] == len(new), (d["name"], d["src_off"], len(new))
        live_ok = {data.hex()}
        if d["kind"] == "cave_v60":
            live_ok.add("00" * len(data))                     # stock 全零
            if v60_old is not None and len(v60_old) == len(data):
                live_ok.add(v60_old.hex())                    # v6.0 旧 cave（与本包相同）
        elif d["kind"] == "cave_new":
            live_ok.add("00" * len(data))                     # stock 全零
        else:
            live_ok.add(bytes.fromhex(META["hooks"][d["name"].replace("hook_", "").upper()]
                                      ["orig_le"]).hex())     # stock
        descs.append(dict(i=len(descs), name=d["name"], kind=d["kind"], pa=hx(d["pa"]),
                          file=d["file"], data=data, src_off=len(new),
                          live_ok=live_ok, gate=d["gate"]))
        new += data
    NEW = bytes(new)
    assert len(NEW) == EXPECTED_NEW, (len(NEW), EXPECTED_NEW)
    assert len(NEW) <= 0x400 and len(descs) <= 8
    for d in descs:
        assert WIN0[0] <= d["pa"] < WIN0[1], (d["name"], hex(d["pa"]))
    return descs, NEW


def print_plan(descs, NEW):
    print("=== v6.1 staging 计划（8 desc / FLAGS=1 / ARM）===")
    for d in descs:
        print("  [%d] %-12s dst PA %#011x len %4d src_off %4d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"]) for d in descs)
    print("  NEW=%dB  DESC=%s" % (len(NEW), desc.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  cave = cave_v60(file 0x2600,288B) + cave_new(file 0x2800,%dB)" % len(C_NEW))
    print("  站点 H1 StatPas 入口 / H2 CE 写点 / H3 事件 setter / H5 PD 环 valid / "
          "H6 End 描述符 / H7 CE_STAT_PAS_TOP_Ctrl")
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 触发一次拍照/录 10s → 读 DONE")
    print("            → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式 read_v61.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
    ap.add_argument("--allow-stale", action="store_true", help="跳过「洞已有本包 magic」警告")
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

    print("\n=== live 门禁（读）===")
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        # 0) 洞预检（本包不清洞；同一 boot 二次 stage 会留下旧 magic ⇒ 判读歧义）
        hole = rd(c, HOLE_PA + BEGIN, END - BEGIN, "hole-pre")
        stale = []
        for t, off in HOLES.items():
            m, cnt = struct.unpack_from("<II", hole, off - BEGIN)
            if m == MAGICS[t] and cnt > 0:
                stale.append("%s magic=%#x count=%d" % (t, m, cnt))
        print("  洞预检: %s  %s" % ("; ".join(stale) if stale else "六个 magic 均无本包数据",
                                   "!! 同一 boot 旧数据" if stale else "OK(干净)"))
        if stale and not a.allow_stale:
            c.close()
            raise SystemExit("洞已有本包 magic ⇒ 判读会混入旧计数；请先电源周期（或 --allow-stale 强装）")

        # 1) 8 个目标 live 门禁
        EXP = bytearray()
        for d in descs:
            lv = rd(c, d["pa"], len(d["data"]), d["name"])
            if lv.hex() not in d["live_ok"]:
                c.close()
                raise SystemExit("门禁 FAIL：%s %#x live=%s 不在 {stock/v6.0 旧/本包} ⇒ abort"
                                 % (d["name"], d["pa"], lv.hex()[:32] + "…"))
            state = ("stock 全零（将安装）" if not any(lv) else
                     ("已是本包（幂等）" if lv == d["data"] else "旧内容（将替换）"))
            print("  %-12s %#011x len %3dB: %s" % (d["name"], d["pa"], len(lv), state))
            EXP += lv
        EXP = bytes(EXP)
        assert len(EXP) == len(NEW)

        # 2) 组包 + 邮箱
        desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"])
                        for d in descs)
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
        c.write_bytes(el3warm.NEWBUF, NEW)
        c.write_bytes(el3warm.EXPBUF, EXP)
        time.sleep(0.3)
        print("--- 组包 ---")
        print("  NDESC=%d NEW=%dB 邮箱已写（EXP=live）" % (len(descs), len(NEW)))

        # 3) 回读 NEW/EXP/DESC 一致后才 ARM
        if not a.no_verify:
            gn = rd(c, el3warm.NEWBUF, len(NEW), "NEW")
            ge = rd(c, el3warm.EXPBUF, len(EXP), "EXP")
            gd = rd(c, el3warm.DESC, len(desc), "DESC")
            print("--- 缓冲回读 ---")
            print("  NEW: %s  EXP: %s  DESC: %s"
                  % ("OK" if gn == NEW else "FAIL", "OK" if ge == EXP else "FAIL",
                     "OK" if gd == desc else "FAIL"))
            if gn != NEW or ge != EXP or gd != desc:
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

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v59.py -- v5.9「End 前重填 PAS 描述符」staging（3 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + 写桩 PASS）时才用。
⚠ 本包只做「End 前重填描述的写操作 + 只读采样」：写 record+0x1C68（0x120B，池记录内，
  与 stock 写者 0xD4BBCC 完全同一语义）；掉电失效。fill hook 不在本包内（依赖 v5.6 已装）。

门禁（任一不符 ⇒ abort，零写入）：
  · cave_fill 现场 live ∈ {stock 全零, v5.6 cave_fill 首段（被替换）, 本包 cave_fill.bin}；
  · cave_end 现场 live ∈ {stock 全零, 本包 cave_end.bin}；
  · hook_end 现场 live ∈ {stock 098d83d2, v5.5 b ce05cb17, 本包 b 2a07cb17}；
  · **依赖门**：fill thunk hook（file 0x8CB1B0）live 必须 == v5.6 b（74dadc17）——
    否则 fill cave 不会被调用（本包不含 fill hook；先补 v5.6 或改用 4-desc 变体）；
  · EXP = 现场 live 值（门禁校验通过后回填）；NEW = 本包字节；
  · 回读 NEW/EXP/DESC 一致后才 ARM。

描述符（3 ≤ 8 引擎上限；NEW=372B ≤ 0x400）：
  [0] cave_fill  dst PA 0x4_1CA37B80 len 36   （替换 v5.6 fill cave 内容，原位）
  [1] cave_end   dst PA 0x4_1CA38400 len 332  （file 0x2400，stock 零区）
  [2] hook_end   dst PA 0x4_1D776758 len 4    （file 0xD40758: mov x9,#0x1c68 → b cave_end）

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v59/stage_v59.py --plan-only   # 仅打印计划（离线）
  .venv-mac/bin/python work/s9port/probe/v59/stage_v59.py               # 3 desc 一次投送（+ARM）
  .venv-mac/bin/python work/s9port/probe/v59/stage_v59.py --wait-done 120

ARM 之后的正确顺序（SOP §4.1，禁止先电源周期）：
  同一 boot 内 → 按一次快门/录 10s 落卡触发 SMC → 立刻读 DONE（--wait-done 可代劳）
  → DONE=0x5A5AA5A5 且 STATUS=0 → 电源周期进正常模式 → 录 60p ≥30s（fill 链跑 + End 重填）
  → 电源周期回服务模式 → .venv-mac/bin/python work/s9port/probe/v59/read_v59.py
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
META = json.loads((HERE / "build_v59.json").read_text())
FILL = (HERE / "cave_fill.bin").read_bytes()
END = (HERE / "cave_end.bin").read_bytes()
ORDER = ("cave_fill", "cave_end", "hook_end")


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


DESCS = META["stage"]["descs"]
CAVE_FILL_PA = hx(DESCS[0]["pa"])
CAVE_END_PA = hx(DESCS[1]["pa"])
HOOK_END_PA = hx(DESCS[2]["pa"])
EXPECTED_NEW = int(META["stage"]["new_total"])
FILL_HOOK_PA = hx(META["hooks"]["fill"]["site_pa"])
FILL_HOOK_PREV = bytes.fromhex(META["hooks"]["fill"]["prev_live_le"])
FILL_HOOK_STOCK = bytes.fromhex(META["hooks"]["fill"]["stock_le"])
HOLE_PA = hx(META["hole"]["pa"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x1000)
HOLE = dict(msg=0xF00, magic=0xF08, count=0xF0C, fill_count=0xF14)
MAGIC = 0xC9C9


def build_plan():
    descs, new = [], bytearray()
    for d in DESCS:
        name = d["name"]
        data = {"cave_fill": FILL, "cave_end": END,
                "hook_end": bytes.fromhex(META["hooks"]["end"]["new_le"])}[name]
        assert len(data) == d["len"], (name, len(data), d["len"])
        assert d["src_off"] == len(new), (name, d["src_off"], len(new))
        live_ok = {b.hex() for b in (
            bytes.fromhex(d["prev_live_le"]),      # 现场期望（旧内容）
            bytes.fromhex("00" * len(data)),       # stock 全零
            data,                                  # 幂等（已是本包）
        )}
        descs.append(dict(i=len(descs), name=name, kind=d["kind"], pa=d["pa"],
                          data=data, src_off=len(new), live_ok=live_ok,
                          gate=d["exp_gate"]))
        new += data
    NEW = bytes(new)
    assert len(NEW) == EXPECTED_NEW == len(FILL) + len(END) + 4, len(NEW)
    assert len(NEW) <= 0x400 and len(descs) <= 8
    for d in descs:
        assert d["pa"] in range(*WIN0), hex(d["pa"])
    return descs, NEW


def print_plan(descs, NEW):
    print("=== v5.9 staging 计划（3 desc / FLAGS=1 / ARM）===")
    for d in descs:
        print("  [%d] %-10s dst PA %#011x len %4d src_off %4d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"]) for d in descs)
    print("  NEW=%dB  DESC=%s" % (len(NEW), desc.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  依赖：fill hook %#x 必须已是 v5.6 b（%s）" % (FILL_HOOK_PA, FILL_HOOK_PREV.hex()))
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 拍照/录 10s 触发 → 读 DONE")
    print("            → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式 read_v59.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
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
        # 依赖门：fill thunk hook 必须是 v5.6 b（本包不 patch 它）
        fh = rd(c, FILL_HOOK_PA, 4, "fill_hook")
        if fh == FILL_HOOK_STOCK:
            c.close()
            raise SystemExit("依赖门 FAIL：fill hook file 0x8CB1B0 = stock %s（未装 v5.6）"
                             " ⇒ fill cave 不会被调用；先补 v5.6 fill hook 再 stage 本包"
                             % fh.hex())
        if fh != FILL_HOOK_PREV:
            c.close()
            raise SystemExit("依赖门 FAIL：fill hook = %s（期望 v5.6 b %s）⇒ abort"
                             % (fh.hex(), FILL_HOOK_PREV.hex()))
        print("  fill hook %#011x: %s OK（v5.6 b → cave_fill 原位）"
              % (FILL_HOOK_PA, fh.hex()))

        EXP = bytearray()
        for d in descs:
            lv = rd(c, d["pa"], len(d["data"]), d["name"])
            if lv.hex() not in d["live_ok"]:
                c.close()
                raise SystemExit("门禁 FAIL：%s %#x live=%s 不在 {旧内容 %s, stock 全零, 本包} ⇒ abort"
                                 % (d["name"], d["pa"], lv.hex()[:32] + "…",
                                    next(iter(d["live_ok"] - {lv.hex()}))[:32] + "…"))
            state = ("stock 全零（将安装）" if not any(lv) else
                     ("已是本包" if lv == d["data"] else "旧内容（将替换）"))
            print("  %-10s %#011x len %3dB: %s" % (d["name"], d["pa"], len(lv), state))
            EXP += lv
        EXP = bytes(EXP)
        assert len(EXP) == len(NEW)

        # 洞现状（只读；本包不清洞）
        hole = rd(c, HOLE_PA + 0xF00, 0x20, "hole")
        msg, magic, cnt = struct.unpack_from("<Q", hole, 0)[0], \
            struct.unpack_from("<I", hole, 8)[0], struct.unpack_from("<I", hole, 0xC)[0]
        fillc = struct.unpack_from("<I", hole, 0x14)[0]
        print("  洞 0xF00: msg=%s magic=%s count=%d fill_count=%d（%s）"
              % (hex(msg), hex(magic), cnt, fillc,
                 "空/旧残留可覆盖" if magic != MAGIC else "!! 已有本包 magic（count 不清零）"))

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

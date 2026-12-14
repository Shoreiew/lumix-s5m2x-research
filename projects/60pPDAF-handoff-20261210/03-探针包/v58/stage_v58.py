#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v58.py -- v5.8「fill 函数前段门探针」staging（6 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + 写桩 PASS）时才用。
⚠ 本包 5 hook + 1 个合并 cave（5 cave 连续），全部只读采样，不写游戏数据；
  失败模式限于 cave 不执行/采样缺字段，掉电即失效。

门禁（任一不符 ⇒ abort，零写入）：
  · 合并 cave 区 live ∈ {stock 全零, 本包 cave_merged.bin}（旧残留/脏值 ⇒ abort）；
  · hook_p1..p5 live ∈ {stock 原字, 本包 b 编码}；
  · EXP = 现场 live 值（门禁校验通过后回填；NEW = 本包字节）；
  · 回读 NEW/EXP/DESC 一致后才 ARM。

描述符（6 ≤ 8 引擎上限）：
  [0] cave_merged  一次覆盖 5 个连续 cave（592B；file 0x2100..0x2350）
  [1..5] hook_p1..p5 各 4B `b cave_pX`

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v58/stage_v58.py --plan-only   # 仅打印计划（离线）
  .venv-mac/bin/python work/s9port/probe/v58/stage_v58.py               # 6 desc 一次投送（+ARM）
  .venv-mac/bin/python work/s9port/probe/v58/stage_v58.py --wait-done 120

ARM 之后的正确顺序（SOP §4.1，禁止先电源周期）：
  同一 boot 内 → 按一次快门/录 10s 落卡触发 SMC → 立刻读 DONE（--wait-done 可代劳）
  → DONE=0x5A5AA5A5 且 STATUS=0 → 电源周期进正常模式 → 录 60p ≥30s（fill 链跑）
  → 电源周期回服务模式 → .venv-mac/bin/python work/s9port/probe/v58/read_v58.py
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
META = json.loads((HERE / "build_v58.json").read_text())
MERGED = (HERE / "cave_merged.bin").read_bytes()
CAVES = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("p1", "p2", "p3", "p4", "p5")}
ORDER = ("p1", "p2", "p3", "p4", "p5")


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


MERGED_PA = hx(META["cave_merged"]["pa"])
CAVE_PA = {k: hx(META["caves"][k]["pa"]) for k in ORDER}
CAVE_LEN = {k: int(META["caves"][k]["len"]) for k in ORDER}
HOOK_PA = {k: hx(META["hooks"][k]["site_pa"]) for k in ORDER}
HOOK_STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in ORDER}
HOOK_NEW = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in ORDER}
HOLE_PA = hx(META["hole"]["pa"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x1000)
EXPECTED_NEW = int(META["stage"]["new_total"])


def build_plan():
    """6 desc：[0] 合并 cave（一次覆盖 5 cave）+ [1..5] hook；返回 (descs, NEW)。"""
    descs, new = [], bytearray()
    descs.append(dict(i=0, name="cave_merged", kind="merged", pa=MERGED_PA,
                      data=MERGED, src_off=0,
                      gate="cave live ∈ {stock 全零, 本包 cave_merged.bin}"))
    new += MERGED
    for k in ORDER:
        descs.append(dict(i=len(descs), name="hook_%s" % k, kind=k, pa=HOOK_PA[k],
                          data=HOOK_NEW[k], src_off=len(new),
                          gate="hook live ∈ {stock %s, 本包 %s}"
                               % (HOOK_STOCK[k].hex(), HOOK_NEW[k].hex())))
        new += HOOK_NEW[k]
    NEW = bytes(new)
    assert len(NEW) == EXPECTED_NEW == len(MERGED) + 5 * 4, len(NEW)
    assert len(NEW) <= 0x400, "NEW %dB > 0x400" % len(NEW)
    assert len(descs) <= 8, len(descs)
    for d in descs:
        assert d["pa"] in range(*WIN0), hex(d["pa"])
    return descs, NEW


def print_plan(descs, NEW):
    print("=== v5.8 staging 计划（6 desc / FLAGS=1 / ARM）===")
    for d in descs:
        print("  [%d] %-12s dst PA %#011x len %4d src_off %4d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"]) for d in descs)
    print("  NEW=%dB  DESC=%s" % (len(NEW), desc.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 拍照/录 10s 触发 → 读 DONE")
    print("            → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式 read_v58.py")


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

    def stat(b):
        """字节状态：stock 全零 / 本包 / 其它。"""
        return "zero" if not any(b) else ("same" if b == MERGED else "dirty")

    print("\n=== live 门禁（读）===")
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        live = rd(c, MERGED_PA, len(MERGED), "cave_merged")
        st = stat(live)
        if st == "dirty":
            c.close()
            raise SystemExit("门禁 FAIL：合并 cave 区 %#x 既非 stock 全零也非本包 ⇒ abort"
                             % MERGED_PA)
        print("  cave_merged %#011x len %3dB file %#06x: %s"
              % (MERGED_PA, len(MERGED), hx(META["cave_merged"]["file"]),
                 "stock 全零（将安装）" if st == "zero" else "已是本包"))
        hook_live = {}
        for k in ORDER:
            hl = rd(c, HOOK_PA[k], 4, "hook_%s" % k)
            hook_live[k] = hl
            if hl not in (HOOK_STOCK[k], HOOK_NEW[k]):
                c.close()
                raise SystemExit("门禁 FAIL：hook_%s %#x = %s 既非 stock %s 也非本包 b %s ⇒ abort"
                                 % (k, HOOK_PA[k], hl.hex(),
                                    HOOK_STOCK[k].hex(), HOOK_NEW[k].hex()))
            print("  hook_%-2s %#011x file %#08x: %s %s"
                  % (k, HOOK_PA[k], hx(META["hooks"][k]["file"]), hl.hex(),
                     "stock（将 hook）" if hl == HOOK_STOCK[k] else "已是本包 b"))
        # 洞现状（只读；本包不清洞）
        hole = rd(c, HOLE_PA + 0xA00, 0x300, "hole")
        mag = [struct.unpack_from("<I", hole, o - 0xA00)[0] for o in (0xA00, 0xB00, 0xC00)]
        print("  洞 magic P1/P2/P3: %s %s"
              % ([hex(x) for x in mag],
                 "（stock 全零，将从头计数）" if not any(mag) else
                 "（!! 非空：旧残留，判读按 magic 认包、槽仍按 count&7 覆盖）"))

        EXP = live + b"".join(hook_live[k] for k in ORDER)
        assert len(NEW) == len(EXP)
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

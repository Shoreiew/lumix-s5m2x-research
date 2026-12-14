#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v55.py -- v5.5 End 侧 record 描述符探针包 staging（2 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + 写桩 PASS）时才用。
⚠ 本包 hook 站点 = End 函数（file 0xD40758）PAS 描述符判定现场，比 v5.4 Begin thunk
  更靠近消费点；cave 只读 record（不写 record），失败模式限于 count 不增/无字段。
⚠ SOP §3.2 小包规则：本包 2 desc / NEW=224B，符合 ≤2desc/512B。

门禁（任一不符 ⇒ abort，零写入）：
  · cave2 live ∈ {全零 stock, cave_v55.bin}；
  · hook2 live ∈ {stock 098d83d2, 本包 b 编码}；
  · EXP = 现场 live 值（门禁校验通过后回填；NEW = 本包字节）；
  · 回读 NEW/EXP/DESC 一致后才 ARM。

用法（仓库根执行）：
  python work/s9port/probe/v55/stage_v55.py --plan-only   # 仅打印计划（离线，不连相机）
  python work/s9port/probe/v55/stage_v55.py               # 2 desc 一次投送（+ARM）
  python work/s9port/probe/v55/stage_v55.py --wait-done 120  # ARM 后轮询 MB_DONE（拍照触发）

ARM 之后的正确顺序（SOP §4.1，禁止先电源周期）：
  同一 boot 内 → 按一次快门/录 10s 落卡触发 SMC → 立刻读 DONE（--wait-done 可代劳）
  → DONE=0x5A5AA5A5 且 STATUS=0 → 电源周期进正常模式 → 录 60p ≥30s → 电源周期回服务模式
  → python work/s9port/probe/v55/read_v55.py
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
META = json.loads((HERE / "build_v55.json").read_text())
CAVE = (HERE / "cave_v55.bin").read_bytes()

CAVE_PA = int(META["cave"]["pa"], 16)           # 0x4_1CA37E90
HOOK_PA = int(META["hook"]["site_pa"], 16)      # 0x4_1D776758
HOLE_PA = int(META["hole"]["pa"], 16)           # 0x4_1A000000
HOOK_STOCK = bytes.fromhex(META["hook"]["orig_le"])
HOOK_NEW = bytes.fromhex(META["hook"]["new_le"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x1000)


def build_plan():
    """2 desc：①cave2 ②hook2；返回 (descs, NEW, EXP 占位长度)。"""
    descs = [
        dict(i=0, name="cave2", pa=CAVE_PA, data=CAVE, src_off=0,
             gate="cave2 live ∈ {全零, cave_v55.bin}"),
        dict(i=1, name="hook2", pa=HOOK_PA, data=HOOK_NEW, src_off=len(CAVE),
             gate="hook2 live ∈ {stock 098d83d2, 本包 b}"),
    ]
    NEW = b"".join(d["data"] for d in descs)
    assert len(NEW) == len(CAVE) + 4 == 224, len(NEW)
    assert len(NEW) <= 0x400, "NEW %dB > 0x400" % len(NEW)
    assert CAVE_PA in range(*WIN0) and HOOK_PA in range(*WIN0)
    return descs, NEW


def print_plan(descs, NEW):
    print("=== v5.5 staging 计划（2 desc / FLAGS=1 / ARM）===")
    for d in descs:
        print("  [%d] %-6s dst PA %#011x len %4d src_off %3d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    print("  NEW=%dB  DESC=%s" % (len(NEW), b"".join(
        struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"]) for d in descs).hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 拍照/录 10s 触发 → 读 DONE")
    print("            → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式 read_v55.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数（拍照触发）")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
    a = ap.parse_args()

    descs, NEW = build_plan()
    print_plan(descs, NEW)
    if a.plan_only:
        print("（--plan-only：未连接相机，零写入）")
        return 0

    import el3warm  # 延迟导入：--plan-only 不碰 USB

    def rd(cam, pa, n, tag="", tries=6):
        """对齐 4B 读任意区间（apply_m7 同款）；超时=读失败，不是内容不一致。"""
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
        cave_live = rd(c, CAVE_PA, len(CAVE), "cave2")
        cave_stock = cave_live == b"\0" * len(cave_live)
        cave_mine = cave_live == CAVE
        if not (cave_stock or cave_mine):
            c.close()
            raise SystemExit("门禁 FAIL：cave2 %#x = %s… 既非全零也非 cave_v55.bin ⇒ abort"
                             % (CAVE_PA, cave_live[:16].hex()))
        print("  cave2   %#011x len %d: %s" % (CAVE_PA, len(CAVE),
                                               "stock 全零（将写入）" if cave_stock else "已是本包"))

        hook_live = rd(c, HOOK_PA, 4, "hook2")
        if hook_live not in (HOOK_STOCK, HOOK_NEW):
            c.close()
            raise SystemExit("门禁 FAIL：hook2 %#x = %s 既非 stock %s 也非本包 b %s ⇒ abort"
                             % (HOOK_PA, hook_live.hex(), HOOK_STOCK.hex(), HOOK_NEW.hex()))
        print("  hook2   %#011x: %s %s" % (HOOK_PA, hook_live.hex(),
                                           "stock（将 hook）" if hook_live == HOOK_STOCK
                                           else "已是本包 b"))

        # 洞 0x300 区现状（只读；本包不清洞，仅提示 count 起点）
        hole_head = rd(c, HOLE_PA + 0x300, 8, "hole_head")
        hm, hc = struct.unpack("<II", hole_head)
        print("  洞0x300: magic=%#x count=%d %s"
              % (hm, hc, "（stock 全零，count 从 0 起）" if not hm and not hc else
                 "（!! 非空：旧残留/上次 v5.5 的 count，判读按 magic 认包、槽仍按 count&7 覆盖）"))

        # EXP = 现场 live（校验通过后回填）
        EXP = cave_live + hook_live
        descs = [dict(d, exp=cave_live) if d["i"] == 0 else dict(d, exp=hook_live)
                 for d in descs]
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
        print("  NDESC=%d NEW=%dB 邮箱已写（EXP=live：cave2 %s / hook2 %s）"
              % (len(descs), len(NEW), cave_live[:8].hex(), hook_live.hex()))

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
            raise SystemExit(2)

        if a.wait_done:
            print("--- 等触发（%ds）：请在同一 boot 内按一次快门/录 10s 落卡 ---" % a.wait_done)
            t0 = time.time()
            done = 0
            while time.time() - t0 < a.wait_done:
                done = c.read32(el3warm.MB_DONE)
                if done:
                    break
                time.sleep(2.0)
            st = c.read32(el3warm.MB_STATUS)
            print("  DONE=%s STATUS=%s SEQ=%d APPLIED=%d SKIPPED=%d NDESC=%d FLAGS=%d"
                  % (hex(done), hex(st), c.read32(el3warm.MB_SEQ),
                     c.read32(el3warm.MB_APPLIED), c.read32(el3warm.MB_SKIPPED),
                     c.read32(el3warm.MB_NDESC), c.read32(el3warm.MB_FLAGS)))
            if done != 0x5A5AA5A5:
                print("  !! DONE 未到 = 写桩没被 SMC 触发（再拍一张/换触发，禁止先电源周期）")
            elif st != 0:
                print("  !! STATUS != 0 = 被拒（EXP 不匹配/越窗/len 超限）→ 查 DESC/EXP 重新 stage")
            else:
                print("  ✓ staging 应用成功（DONE/STATUS/APPLIED 正常）")
        else:
            print("  下一步（同一 boot）：拍照/录 10s 落卡触发 → 先读 DONE 再关机；"
                  "可加 --wait-done 120 自动轮询。")
        c.close()
    except SystemExit:
        raise
    except Exception as e:
        try:
            c.close()
        except Exception:
            pass
        raise SystemExit("staging 异常：%r（异常后勿假设已应用，先读 DONE）" % (e,))

    print("\n上机顺序（SOP §4.1）：")
    print("  1) 本 boot：拍照触发 → DONE=0x5A5AA5A5/STATUS=0 → 电源周期")
    print("  2) 正常模式录制 60p ≥30s（录制中 End 站点被命中，cave 写洞）")
    print("  3) 电源周期 → 服务模式 2370 → read_v55.py 判读")
    print("  回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

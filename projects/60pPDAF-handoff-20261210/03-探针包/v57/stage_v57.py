#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v57.py -- v5.7「填充目标/时序探针」staging（4 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + 写桩 PASS）时才用。
⚠ 本包 2 hook（填充写者 memcpy 之后 file 0xD4BCD0 / Begin memset 之前 file 0xD3B514）
   + 2 cave，全部只读采样，不写游戏数据；失败模式限于 cave 不执行/采样缺字段。

门禁（任一不符 ⇒ abort，零写入）：
  · cave_d/cave_e live ∈ {stock 全零, 本包 cave_*.bin}（旧残留/脏值 ⇒ abort）；
  · hook_d/hook_e live ∈ {stock 原字, 本包 b 编码}；
  · EXP = 现场 live 值（门禁校验通过后回填；NEW = 本包字节）；
  · 回读 NEW/EXP/DESC 一致后才 ARM。

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v57/stage_v57.py --plan-only   # 仅打印计划（离线）
  .venv-mac/bin/python work/s9port/probe/v57/stage_v57.py               # 4 desc 一次投送（+ARM）
  .venv-mac/bin/python work/s9port/probe/v57/stage_v57.py --wait-done 120

ARM 之后的正确顺序（SOP §4.1，禁止先电源周期）：
  同一 boot 内 → 按一次快门/录 10s 落卡触发 SMC → 立刻读 DONE（--wait-done 可代劳）
  → DONE=0x5A5AA5A5 且 STATUS=0 → 电源周期进正常模式 → 录 60p ≥30s（End/Begin/填充都跑）
  → 电源周期回服务模式 → .venv-mac/bin/python work/s9port/probe/v57/read_v57.py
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
META = json.loads((HERE / "build_v57.json").read_text())
CAVES = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("d", "e")}
ORDER = ("d", "e")            # desc 顺序：caveD, hookD, caveE, hookE

CAVE_PA = {k: int(META["caves"][k]["pa"], 16) if isinstance(META["caves"][k]["pa"], str)
           else int(META["caves"][k]["pa"]) for k in ORDER}
CAVE_LEN = {k: int(META["caves"][k]["len"]) for k in ORDER}
HOOK_PA = {k: int(META["hooks"][k]["site_pa"], 16) if isinstance(META["hooks"][k]["site_pa"], str)
           else int(META["hooks"][k]["site_pa"]) for k in ORDER}
HOOK_STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in ORDER}
HOOK_NEW = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in ORDER}
HOLE_PA = int(META["hole"]["pa"], 16) if isinstance(META["hole"]["pa"], str) else int(META["hole"]["pa"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x1000)


def build_plan():
    """4 desc：caveD, hookD, caveE, hookE；返回 (descs, NEW)。"""
    descs, new = [], bytearray()
    for k in ORDER:
        descs.append(dict(i=len(descs), name="cave_%s" % k, kind=k,
                          pa=CAVE_PA[k], data=CAVES[k], src_off=len(new),
                          gate="cave live ∈ {stock 全零, 本包}"))
        new += CAVES[k]
        descs.append(dict(i=len(descs), name="hook_%s" % k, kind=k,
                          pa=HOOK_PA[k], data=HOOK_NEW[k], src_off=len(new),
                          gate="hook live ∈ {stock %s, 本包 %s}"
                               % (HOOK_STOCK[k].hex(), HOOK_NEW[k].hex())))
        new += HOOK_NEW[k]
    NEW = bytes(new)
    assert len(NEW) == sum(CAVE_LEN.values()) + 8 == int(META["stage"]["new_total"]), len(NEW)
    assert len(NEW) <= 0x400, "NEW %dB > 0x400" % len(NEW)
    for d in descs:
        assert d["pa"] in range(*WIN0), hex(d["pa"])
    return descs, NEW


def print_plan(descs, NEW):
    print("=== v5.7 staging 计划（4 desc / FLAGS=1 / ARM）===")
    for d in descs:
        print("  [%d] %-10s dst PA %#011x len %4d src_off %3d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    desc = b"".join(struct.pack("<QII", d["pa"], len(d["data"]), d["src_off"]) for d in descs)
    print("  NEW=%dB  DESC=%s" % (len(NEW), desc.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 拍照/录 10s 触发 → 读 DONE")
    print("            → 电源周期 → 正常模式录 60p ≥30s → 电源周期 → 服务模式 read_v57.py")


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
        cave_live = {}
        for k in ORDER:
            live = rd(c, CAVE_PA[k], CAVE_LEN[k], "cave_%s" % k)
            cave_live[k] = live
            if live == b"\0" * len(live):
                state = "stock 全零（将安装）"
            elif live == CAVES[k]:
                state = "已是本包"
            else:
                c.close()
                raise SystemExit("门禁 FAIL：cave_%s %#x 既非 stock 全零也非本包 ⇒ abort"
                                 % (k, CAVE_PA[k]))
            print("  cave_%-2s %#011x len %3d file %#06x: %s"
                  % (k, CAVE_PA[k], CAVE_LEN[k], int(META["caves"][k]["file"]), state))
        hook_live = {}
        for k in ORDER:
            live = rd(c, HOOK_PA[k], 4, "hook_%s" % k)
            hook_live[k] = live
            if live not in (HOOK_STOCK[k], HOOK_NEW[k]):
                c.close()
                raise SystemExit("门禁 FAIL：hook_%s %#x = %s 既非 stock %s 也非本包 b %s ⇒ abort"
                                 % (k, HOOK_PA[k], live.hex(),
                                    HOOK_STOCK[k].hex(), HOOK_NEW[k].hex()))
            print("  hook_%-2s %#011x file %#08x: %s %s"
                  % (k, HOOK_PA[k], int(META["hooks"][k]["file"]), live.hex(),
                     "stock（将 hook）" if live == HOOK_STOCK[k] else "已是本包 b"))
        # 洞现状（只读；本包不清洞）
        hole = rd(c, HOLE_PA + 0x800, 0x200, "hole")
        mag = struct.unpack_from("<I", hole, 0x000)[0], struct.unpack_from("<I", hole, 0x140)[0]
        print("  洞 magic: D=%#x E=%#x %s"
              % (mag[0], mag[1],
                 "（stock 全零，将从头计数）" if not any(mag) else
                 "（!! 非空：旧残留，判读按 magic 认包、槽仍按 count&7 覆盖）"))

        EXP = b"".join([cave_live[k] for k in ORDER] + [hook_live[k] for k in ORDER])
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
    print("  2) 正常模式录制 60p ≥30s（填充写者 + Begin 两站点命中，cave 写洞）")
    print("  3) 电源周期 → 服务模式 2370 → read_v57.py 判读")
    print("  回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

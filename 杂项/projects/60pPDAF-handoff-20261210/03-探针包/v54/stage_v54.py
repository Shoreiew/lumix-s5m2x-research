#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v54.py -- v5.4 录制中真相探针包 staging（单 Cam 长会话 / cap48=4000 / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + 写桩 PASS）时才用。
⚠ SOP §9 追加实测：0x8CB110（Begin thunk）是历史最高风险 hook（曾触发黑屏冷启动）；
  本包 cave 已做范围检查+magic 先落盘，但首次上机仍建议 --phase 拆包、先 code-only 观察存活。
⚠ SOP §3.2 小包规则（每轮 ≤2 desc / NEW ≤512B）：本包 5 desc / NEW=748B 属于"一次投送"，
  与行文规则冲突；如遇中途 abort，用 --phase data / --phase code 两轮投送（同 boot 内可连投）。

门禁（任一不符 ⇒ abort，零写入）：
  · SDM10 192B：任意值（EXP=live 记录；NEW=完整 h1v3 m7_payload[0:192]，含 +0x8E=1）；
  · map/TG/VdOut/T0 四段：live 必须 == payload 对应段，否则 abort（先补 h1v3 四段）；
  · E1 4B：live ∈ {60260034 stock, 1f2003d5 NOP}；
  · hook 4B：live ∈ {f353bea9 stock, 本包 b 编码}；
  · cave 区：live ∈ {全零, cave_v54.bin}；
  · 洞清区：EXP=live（任意历史内容）。

用法（仓库根执行）：
  python work/s9port/probe/v54/stage_v54.py                 # 5 desc 一次投送（+ARM）
  python work/s9port/probe/v54/stage_v54.py --phase data     # ①SDM10+E1（2 desc）
  python work/s9port/probe/v54/stage_v54.py --phase code     # ③cave+④hook+⑤清洞（3 desc）
  python work/s9port/probe/v54/stage_v54.py --wait-done 120  # ARM 后轮询 MB_DONE（拍照触发）
  ... --clear-len 0x100                                      # 严格按 256B 清洞（默认 0x160）

ARM 之后的正确顺序（SOP §4.1，禁止先电源周期）：
  同一 boot 内 → 按一次快门/录 10s 落卡触发 SMC → 立刻读 DONE（--wait-done 可代劳）
  → DONE=0x5A5AA5A5 且 STATUS=0 → 电源周期进正常模式 → 录 60p ≥30s → 电源周期回服务模式
  → python work/s9port/probe/v54/read_v54.py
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
import el3warm  # noqa: E402

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v54.json").read_text())
CAVE = (HERE / "cave_v54.bin").read_bytes()
PAY = (ROOT / "work" / "mode7" / "m7_payload.bin").read_bytes()
EXP = (ROOT / "work" / "mode7" / "m7_expect.bin").read_bytes()

APP_PA = 0x4_1CA36000
CAVE_PA = int(META["cave"]["pa"], 16)
SDM_PA = int(META["sdm10"]["pa"], 16)
E1_PA = int(META["e1"]["pa"], 16)
HOOK_PA = int(META["hook"]["site_pa"], 16)
HOLE_PA = int(META["hole"]["pa"], 16)
E1_STOCK = bytes.fromhex(META["e1"]["stock_le"])
E1_NOP = bytes.fromhex(META["e1"]["new_le"])
HOOK_STOCK = bytes.fromhex(META["hook"]["orig_le"])
HOOK_NEW = bytes.fromhex(META["hook"]["new_le"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x1000)


def rd(cam, pa, n, tag="", tries=6):
    """对齐 4B 读任意区间（apply_m7 同款）；超时=读失败，不是内容不一致。"""
    start = pa & ~3
    end = (pa + n + 3) & ~3
    buf = bytearray()
    a = start
    while a < end:
        for _ in range(tries):
            try:
                buf += cam.read48(a)
                break
            except Exception:
                time.sleep(0.8)
        else:
            raise SystemExit("read timeout %#x %s（USB/会话问题；不是内容不一致）" % (a, tag))
        a += 4
    off = pa - start
    return bytes(buf[off:off + n])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["all", "data", "code"], default="all")
    ap.add_argument("--clear-len", default=None, help="清洞字节数（默认 json 0x160；任务行文 0x100）")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数（拍照触发后）")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
    a = ap.parse_args()
    clear_len = int(a.clear_len, 0) if a.clear_len else int(META["stage"]["clear"]["len"], 16)
    assert clear_len <= 0x400
    clear_new = b"\0" * clear_len

    parts = []            # (pa, data, exp, label, src_off)
    def add(pa, data, exp, label):
        parts.append((pa, data, exp, label, sum(len(p[1]) for p in parts)))

    print("=== v5.4 staging（phase=%s）===" % a.phase)
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        print("--- 门禁（live 读）---")
        sdm_live = rd(c, SDM_PA, 192, "SDM10")
        diff = [i for i in range(192) if sdm_live[i] != PAY[i]]
        print("  SDM10 192B: 任意（EXP=live）；live vs h1v3 差异 %d 字节；+0x8E=%#x（h1v3=1）"
              % (len(diff), sdm_live[0x8E]))
        print("    live==stock? %s  live==h1v3? %s"
              % (sdm_live == EXP[0:192], sdm_live == PAY[0:192]))

        four_ok = True
        for seg in META["h1v3_four"]:
            pa = int(seg["pa"], 16)
            ln = seg["len"]
            want = PAY[int(seg["payload_off"]):int(seg["payload_off"]) + ln]
            live = rd(c, pa, ln, seg["name"])
            ok = live == want
            four_ok &= ok
            print("  %-12s PA %#x len %2d live %s %s"
                  % (seg["name"], pa, ln, live.hex(),
                     "OK(==payload)" if ok else "!! != payload（stock=%s）"
                     % EXP[int(seg["payload_off"]):int(seg["payload_off"]) + ln].hex()))
        if not four_ok:
            c.close()
            raise SystemExit(
                "门禁 FAIL：h1v3 四段（map/TG/VdOut/T0）未就绪 ⇒ abort 零写入。\n"
                "  先补：服务模式装桩后跑 work/mode7/apply_m7.py（h1v3 五件套），"
                "或确认上一轮 h1v3 staging 的 DONE/STATUS 后重进服务模式再读。")

        e1_live = rd(c, E1_PA, 4, "E1")
        if e1_live not in (E1_STOCK, E1_NOP):
            c.close()
            raise SystemExit("门禁 FAIL：E1(%#x)=%s 既非 stock %s 也非 NOP %s ⇒ abort"
                             % (E1_PA, e1_live.hex(), E1_STOCK.hex(), E1_NOP.hex()))
        print("  E1 4B: %s %s" % (e1_live.hex(),
                                  "stock（将 NOP）" if e1_live == E1_STOCK else "已是 NOP"))

        hook_live = rd(c, HOOK_PA, 4, "hook")
        if hook_live not in (HOOK_STOCK, HOOK_NEW):
            c.close()
            raise SystemExit("门禁 FAIL：hook(%#x)=%s 既非 stock %s 也非本包 b %s ⇒ abort"
                             % (HOOK_PA, hook_live.hex(), HOOK_STOCK.hex(), HOOK_NEW.hex()))
        print("  hook 4B: %s %s" % (hook_live.hex(),
                                    "stock（将 hook）" if hook_live == HOOK_STOCK else "已是本包 b"))

        cave_live = rd(c, CAVE_PA, len(CAVE), "cave")
        cave_stock = cave_live == b"\0" * len(cave_live)
        cave_mine = cave_live == CAVE
        if not (cave_stock or cave_mine):
            c.close()
            raise SystemExit("门禁 FAIL：cave 区 %s 既非全零也非 cave_v54.bin ⇒ abort"
                             % cave_live[:16].hex())
        print("  cave %dB: %s %s" % (len(CAVE), cave_live[:8].hex(),
                                      "stock 全零" if cave_stock else "已是本包"))

        if a.phase in ("all", "data"):
            add(SDM_PA, PAY[0:192], sdm_live, "sdm10_192")
            add(E1_PA, E1_NOP, e1_live, "e1_nop")
        if a.phase in ("all", "code"):
            add(CAVE_PA, CAVE, cave_live, "cave")
            add(HOOK_PA, HOOK_NEW, hook_live, "hook")
            add(HOLE_PA + 0x100, clear_new, rd(c, HOLE_PA + 0x100, clear_len, "hole"),
                "hole_clear")

        descs = [(pa, len(data), off) for pa, data, exp, label, off in parts]
        NEW = b"".join(p[1] for p in parts)
        EXPCT = b"".join(p[2] for p in parts)
        assert len(NEW) == len(EXPCT)
        if len(NEW) > 0x400:
            c.close()
            raise SystemExit("NEW %dB > 0x400 ⇒ 必须拆包（--phase data/code）" % len(NEW))
        desc = b"".join(struct.pack("<QII", pa, ln, off) for pa, ln, off in descs)
        print("--- 组包 ---")
        for i, (pa, ln, off) in enumerate(descs):
            print("  [%d] %-10s dst PA %#011x len %4d src_off %3d"
                  % (i, parts[i][3], pa, ln, off))
        print("  NDESC=%d NEW=%dB（≤0x400）FLAGS=1" % (len(descs), len(NEW)))

        # ---------- 写邮箱 ----------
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
        c.write_bytes(el3warm.EXPBUF, EXPCT)
        time.sleep(0.3)

        # ---------- 回读校验 ----------
        if not a.no_verify:
            gn = rd(c, el3warm.NEWBUF, len(NEW), "NEW")
            ge = rd(c, el3warm.EXPBUF, len(EXPCT), "EXP")
            gd = rd(c, el3warm.DESC, len(desc), "DESC")
            print("--- 缓冲回读 ---")
            print("  NEW: %s  EXP: %s  DESC: %s"
                  % ("OK" if gn == NEW else "FAIL", "OK" if ge == EXPCT else "FAIL",
                     "OK" if gd == desc else "FAIL"))
            if gn != NEW or ge != EXPCT or gd != desc:
                c.close()
                raise SystemExit("缓冲校验失败，勿触发（先查 USB/重进服务模式，勿重复 stage）")
        else:
            print("（--no-verify 跳过缓冲回读）")

        # ---------- ARM ----------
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

        # ---------- 可选：等触发后读 DONE ----------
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
            print("  下一步（同一 boot）：按一次快门/录 10s 落卡触发 → 先读 DONE 再关机；")
            print("  可加 --wait-done 120 自动轮询。")
        c.close()
    except SystemExit:
        raise
    except Exception as e:
        try:
            c.close()
        except Exception:
            pass
        raise SystemExit("staging 异常：%r（切勿在异常后关机前假设已应用）" % (e,))

    print("\n上机顺序（SOP §4.1）：")
    print("  1) 本 boot：拍照触发 → DONE=0x5A5AA5A5/STATUS=0 → 电源周期")
    print("  2) 正常模式录制 60p ≥30s（录制中 hook 写洞）→ 先记下录制时长")
    print("  3) 电源周期 → 服务模式 2370 → read_v54.py 判读")
    print("  回滚：电源周期/拔电池（DRAM 补丁与洞全部失效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

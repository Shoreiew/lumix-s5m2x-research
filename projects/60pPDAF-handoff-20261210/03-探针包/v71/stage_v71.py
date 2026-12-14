#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v71.py -- v7.1 修正版只读探针 staging（8 desc / FLAGS=1 / 回读后 ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 04DA:2370 + 写桩 PASS）时才用。
⚠ 本包只读：7 个 hook b → 同一合并 cave（file 0x2000），cave 只写 DRAM 洞
   VA 0x1_1A000000 + 0x2000..0x2C3F 的计数/采样区；掉电/拔电池失效（warm power cycle 保留，
   术语统一见审计 §2.6：warm power cycle / battery reset / app reload）。

门禁（任一不符 ⇒ abort，零写入）：
  · cave payload 现场 live[:code_len] ∈ {stock 全零, 本包 cave 代码}；
  · 7 个 hook 现场 live ∈ {stock 原字, 本包 b}；
  · 洞预检：7 个站点 magic 不得已是本包魔数（同一 boot 二次 stage 的脏数据会让判读歧义；
    需先 warm power cycle；--allow-stale 可强装）；
  · EXP = 现场 live 值（cave 用本包 payload：代码+pad+boot nonce）；NEW = 本包字节；
  · 回读 NEW/EXP/DESC 一致后才 ARM。
  --min（USB 不稳时）：跳过 cave 现场读（假设 stock 全零），只读 7 个 hook。
  --boot-nonce：显式 8B 十六进制（16 hex 字符）；默认随机（os.urandom）。
  --out：stage 结果 JSON（boot_nonce / descs / 回读结果 / 时间）。
  --raw：打印 NEW payload hex（供 json/日志留档）。

描述符（8 ≤ 引擎上限；NEW ≤ 0x400）：
  [0] cave_merged   dst PA 0x4_1CA38000 len 984（file 0x2000；含尾部 8B boot nonce）
  [1] hook_statpas_entry 0x4_1D724E80 len 4
  [2] hook_gate_after    0x4_1D725004 len 4
  [3] hook_ce_write      0x4_1D726570 len 4
  [4] hook_af_pd         0x4_1CDBFACC len 4
  [5] hook_mode_ident    0x4_1D2E4478 len 4
  [6] hook_fill_lr       0x4_1D3021B0 len 4
  [7] hook_g2_lr         0x4_1D2D1050 len 4
两窗：窗0 0x4_10000000..0x4_30000000（8 desc 全在此）；窗1(洞) 0x4_1A000000..0x4_1A004000。

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v71/stage_v71.py --plan-only
  .venv-mac/bin/python work/s9port/probe/v71/stage_v71.py --out /tmp/stage71.json
  .venv-mac/bin/python work/s9port/probe/v71/stage_v71.py --min --boot-nonce 00112233445566aa
  .venv-mac/bin/python work/s9port/probe/v71/stage_v71.py --wait-done 120
"""
import argparse
import json
import os
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "work" / "ctl"))
sys.path.insert(0, str(ROOT / "work" / "el3warm"))

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v71.json").read_text())
CAVE_CODE = (HERE / "cave_code_only.bin").read_bytes()
CAVE_PAYLOAD_TPL = (HERE / "cave_merged.bin").read_bytes()
NEW_TPL = (HERE / "payload_new.bin").read_bytes()
DESC_TPL = (HERE / "payload_desc.bin").read_bytes()

HOLE_PA = int(META["hole"]["pa"], 16)
CAVE_PA = int(META["caves"]["merged"]["pa"], 16)
CAVE_CODE_LEN = int(META["caves"]["merged"]["code_len"])
NONCE_OFF = int(META["caves"]["merged"]["nonce_off"])
NONCE_LEN = int(META["caves"]["merged"]["nonce_len"])
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE_PA, HOLE_PA + 0x4000)
REGIONS = {k: (int(v[0], 16), int(v[1], 16))
           for k, v in META["hole"]["per_hook_regions"].items()}
HOOKS = {k: dict(file=int(v["file"], 16), pa=int(v["site_pa"], 16),
                 orig=bytes.fromhex(v["orig_le"]), new=bytes.fromhex(v["new_le"]),
                 role=v["role"]) for k, v in META["hooks"].items()}

MAGIC = {"statpas_entry": 0x1001, "gate_after": 0x1002, "ce_write": 0x1003,
         "af_pd": 0x1004, "mode_ident": 0x1005, "fill_lr": 0x1006, "g2_lr": 0x1007}


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def build_payload(boot_nonce):
    """cave payload = cave 代码 + pad + 8B boot nonce；NEW = payload + 7 hook 字。"""
    assert len(boot_nonce) == NONCE_LEN, (len(boot_nonce), NONCE_LEN)
    payload = bytearray(CAVE_PAYLOAD_TPL)
    assert payload[:CAVE_CODE_LEN] == CAVE_CODE
    payload[NONCE_OFF:NONCE_OFF + NONCE_LEN] = boot_nonce
    new = bytes(payload) + b"".join(HOOKS[k]["new"] for k in HOOK_ORDER)
    desc = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"])
                    for d in META["stage"]["descs"])
    desc = bytearray(desc)
    struct.pack_into("<I", desc, 8, len(payload))       # desc[0].len = cave payload 长度
    return bytes(payload), new, bytes(desc)


HOOK_ORDER = ["statpas_entry", "gate_after", "ce_write", "af_pd", "mode_ident",
              "fill_lr", "g2_lr"]


def build_plan(boot_nonce):
    """返回 (descs, payload, NEW, DESC)。descs 与 json 顺序一致，cave 长度=payload。"""
    payload, new, desc_bin = build_payload(boot_nonce)
    descs = []
    assert len(META["stage"]["descs"]) == 8
    for i, d in enumerate(META["stage"]["descs"]):
        pa, ln, src = struct.unpack_from("<QII", desc_bin, i * 16)
        if i == 0:
            data = payload
        else:
            data = HOOKS[HOOK_ORDER[i - 1]]["new"]
        assert ln == len(data) and src == sum(
            len(payload) if j == 0 else 4 for j in range(i)), (i, ln, src)
        descs.append(dict(i=i, name=d["name"], kind=d["kind"], pa=pa, data=data,
                          src_off=src, gate=d["exp_gate"],
                          orig=(bytes.fromhex(d["prev_live_le"]) if not d["stock_zero"] else None)))
    assert len(new) == len(NEW_TPL), (len(new), len(NEW_TPL))
    assert len(desc_bin) == len(DESC_TPL), (len(desc_bin), len(DESC_TPL))
    assert len(new) <= 0x400 and len(descs) <= 8
    for d in descs:
        lo, hi = WIN0
        assert lo <= d["pa"] < hi, (d["name"], hex(d["pa"]))
    assert descs[0]["pa"] == CAVE_PA
    return descs, payload, new, desc_bin


def print_plan(descs, payload, new, desc_bin, boot_nonce):
    print("=== v7.1 staging 计划（8 desc / FLAGS=1 / 回读后 ARM）===")
    print("  boot_nonce = %s（写在 cave payload 尾部 +%#x；read 回读并计入 JSON）"
          % (boot_nonce.hex(), NONCE_OFF))
    for d in descs:
        print("  [%d] %-18s dst PA %#011x len %4d src_off %4d  %s"
              % (d["i"], d["name"], d["pa"], len(d["data"]), d["src_off"], d["gate"]))
    print("  NEW=%dB  DESC=%s" % (len(new), desc_bin.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1" % (*WIN0, *WIN1))
    print("  洞区间（每站点独立 64B 行，互不共享）：")
    for k, (lo, hi) in REGIONS.items():
        print("    %-14s 0x%04x..0x%04x" % (k, lo, hi))


def read_stale(cam, rd):
    """洞预检：返回 7 站点是否已有本包 magic。"""
    stale = {}
    for k, (lo, hi) in REGIONS.items():
        raw = rd(cam, HOLE_PA + lo, 4, "pre-" + k)
        w = struct.unpack("<I", raw)[0]
        stale[k] = (w >> 16) == MAGIC[k] and (w & 0xFFFF) > 0
    return stale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--min", action="store_true",
                    help="最小读模式：跳过 cave 现场读（假设 stock 全零），只读 7 hook")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
    ap.add_argument("--allow-stale", action="store_true", help="跳过「洞已有本包 magic」中止")
    ap.add_argument("--boot-nonce", default="", help="8B boot nonce（16 hex 字符）；默认随机")
    ap.add_argument("--out", default="", help="stage 结果 JSON 路径（默认 v71/stage_v71_<nonce>.json）")
    ap.add_argument("--raw", action="store_true", help="打印 NEW payload hex（留档）")
    ap.add_argument("--chunk", type=int, default=16,
                    help="0x9C 半字写的分块字节数（默认 16；298 验证值）")
    ap.add_argument("--pause", type=float, default=0.5,
                    help="每块后暂停秒数（默认 0.5；298 验证值）")
    ap.add_argument("--fast", action="store_true", help="用旧的无分块写（仅离线/应急）")
    a = ap.parse_args()

    if a.boot_nonce:
        nonce = bytes.fromhex(a.boot_nonce)
        if len(nonce) != NONCE_LEN:
            raise SystemExit("--boot-nonce 必须 %d B（%d hex 字符）" % (NONCE_LEN, NONCE_LEN * 2))
    else:
        nonce = os.urandom(NONCE_LEN)
    descs, payload, new, desc_bin = build_plan(nonce)
    print_plan(descs, payload, new, desc_bin, nonce)
    if a.raw:
        print("  NEW hex: %s" % new.hex())
    if a.plan_only:
        print("（--plan-only：未连接相机，零写入）")
        return 0

    import el3warm  # 延迟导入：--plan-only 不碰 USB

    def rd_page(cam, pa, n, tag=""):
        """SRAM 邮箱回读用 0x5C（<4 GiB，1 KiB/帧）；**不要用于 0x4_ 的 DRAM**（240：0x5C 地址只有 32 位）。"""
        try:
            return cam.read_bytes(pa, n)
        except Exception as e:                       # noqa: BLE001
            if n <= 64:
                return rd(cam, pa, n, tag)
            raise SystemExit("0x5C 页读失败 %#x %s：%r（读失败≠内容不一致）" % (pa, tag, e))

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

    def write_paced(cam, addr, data, tag="", chunk=16, pause=0.5):
        """0x9C 半字写：16 B/块 + 0.5 s 暂停 + 只补写差异半字（298/385 验证的稳定形态）。
        会话请求预算约 450；本包 NEW+EXP+DESC ≈ 2168 B ≈ 1084 半字，必须分块节流；
        若中途 wedge，电源周期后重跑本脚本即可（ARM 前失败不会写 app）。"""
        cur = cam.read_bytes(addr, len(data))
        todo = [i for i in range(0, len(data), 2) if cur[i:i + 2] != data[i:i + 2]]
        print("  %-10s %#x %dB：已有 %d/%d 半字一致，需写 %d 半字"
              % (tag, addr, len(data), (len(data) - len(todo)) // 2,
                 len(data) // 2, len(todo) // 2))
        wrote = 0
        for i in todo:
            v = int.from_bytes(data[i:i + 2], "little")
            for attempt in range(4):
                try:
                    cam.write16(addr + i, v)
                    break
                except Exception as e:               # noqa: BLE001
                    if attempt == 3:
                        raise SystemExit("0x9C 写失败 %#x+%#x %s：%r ⇒ 电源周期后重跑本脚本"
                                         "（ARM 前失败不会写 app）" % (addr, i, tag, e))
                    time.sleep(0.2)
            wrote += 1
            if pause and wrote % max(1, chunk // 2) == 0:
                time.sleep(pause)
        if pause:
            time.sleep(pause)
        back = cam.read_bytes(addr, len(data))
        if back != data:
            bad = next(i for i in range(0, len(data), 2) if back[i:i + 2] != data[i:i + 2])
            raise SystemExit("缓冲回读不一致 %s +%#x：重跑本脚本可续写" % (tag, bad))

    result = dict(version="v7.1", probe_hash=META["probe_hash"],
                  boot_nonce=nonce.hex(), timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
                  stage=dict(ndesc=len(descs), new_total=len(new),
                             desc_hex=desc_bin.hex(),
                             descs=[dict(i=d["i"], name=d["name"], pa=hex(d["pa"]),
                                         len=len(d["data"]), src_off=d["src_off"])
                                    for d in descs]),
                  gate={}, readback={}, armed=False, done=None, status=None)
    print("\n=== live 门禁（%s）===" % ("--min：cave 假设全零、只读 7 hook" if a.min
                                       else "默认：读 cave payload + 7 hook"))
    from sess71 import CamBox
    c = CamBox(limit=150, pace=0.01)
    try:
        # 0) 洞预检
        stale = read_stale(c, rd)
        result["stale"] = {k: bool(v) for k, v in stale.items()}
        print("  洞预检：%s" % (", ".join("%s=%s" % (k, "脏" if v else "干净")
                                        for k, v in stale.items())))
        if any(stale.values()) and not a.allow_stale:
            c.close()
            raise SystemExit("洞已有本包 magic（同一 boot 旧数据）⇒ 判读会混入旧计数；"
                             "请先 warm power cycle（或 --allow-stale 强装）")

        # 1) 目标 live 门禁（EXP=live）
        EXP = bytearray()
        if a.min:
            lv = bytes(len(payload))
            print("  %-18s %#011x len %4dB: 假设 stock 全零（--min 不读 cave）"
                  % ("cave_merged", CAVE_PA, len(lv)))
            EXP += lv
        else:
            lv = rd(c, CAVE_PA, len(payload), "cave")
            code_match = lv[:CAVE_CODE_LEN] == CAVE_CODE
            zero = not any(lv)
            if not (code_match or zero):
                c.close()
                raise SystemExit("门禁 FAIL：cave %#x 现场既非 stock 全零也非本包代码 ⇒ abort"
                                 % CAVE_PA)
            result["gate"]["cave"] = "本包(幂等)" if code_match else "stock 全零"
            print("  %-18s %#011x len %4dB: %s（旧 nonce=%s）"
                  % ("cave_merged", CAVE_PA, len(lv),
                     "本包（将更换 boot nonce）" if code_match else "stock 全零（将安装）",
                     lv[NONCE_OFF:NONCE_OFF + NONCE_LEN].hex()))
            EXP += lv
        for k in HOOK_ORDER:
            h = HOOKS[k]
            lv = rd(c, h["pa"], 4, k)
            result["gate"][k] = lv.hex()
            if lv not in (h["orig"], h["new"]):
                c.close()
                raise SystemExit("门禁 FAIL：%s %#x live=%s 不在 {stock,本包 b} ⇒ abort"
                                 % (k, h["pa"], lv.hex()))
            print("  %-18s %#011x: %s %s" % (k, h["pa"], lv.hex(),
                                             "stock（将安装）" if lv == h["orig"] else "本包(幂等)"))
            EXP += lv
        EXP = bytes(EXP)

        # 2) 组包 + 邮箱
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
        if a.fast:
            c.write_bytes(el3warm.DESC, desc_bin)
            c.write_bytes(el3warm.NEWBUF, new)
            c.write_bytes(el3warm.EXPBUF, EXP)
        else:
            write_paced(c, el3warm.DESC, desc_bin, "DESC", a.chunk, a.pause)
            write_paced(c, el3warm.NEWBUF, new, "NEW", a.chunk, a.pause)
            write_paced(c, el3warm.EXPBUF, EXP, "EXP", a.chunk, a.pause)
        time.sleep(0.3)
        print("--- 组包 ---")
        print("  NDESC=%d NEW=%dB 邮箱已写（EXP=live；窗1=%#x..%#x）"
              % (len(descs), len(new), *WIN1))

        # 3) 回读 NEW/EXP/DESC 一致后才 ARM
        if not a.no_verify:
            gn = rd_page(c, el3warm.NEWBUF, len(new), "NEW")
            ge = rd_page(c, el3warm.EXPBUF, len(EXP), "EXP")
            gd = rd_page(c, el3warm.DESC, len(desc_bin), "DESC")
            result["readback"] = dict(new=gn == new, exp=ge == EXP, desc=gd == desc_bin)
            print("--- 缓冲回读 ---")
            print("  NEW: %s  EXP: %s  DESC: %s"
                  % ("OK" if gn == new else "FAIL", "OK" if ge == EXP else "FAIL",
                     "OK" if gd == desc_bin else "FAIL"))
            if gn != new or ge != EXP or gd != desc_bin:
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
        result["armed"] = req == el3warm.MAGIC
        print("--- ARM ---")
        print("  REQ=%s -> %s" % (hex(req), "ARMED" if result["armed"] else "ARM FAIL"))
        if not result["armed"]:
            c.close()
            raise SystemExit("ARM 失败，勿触发；重进服务模式后重试")

        if a.wait_done > 0:
            print("--- 等待 DONE（%ds，期间请触发一次写桩：拍照/录 10s 落卡）---" % a.wait_done)
            t0 = time.time()
            while time.time() - t0 < a.wait_done:
                done = c.read32(el3warm.MB_DONE)
                st_ = c.read32(el3warm.MB_STATUS)
                if done == el3warm.DONE:
                    result["done"] = hex(done)
                    result["status"] = hex(st_)
                    result["applied"] = c.read32(el3warm.MB_APPLIED)
                    result["skipped"] = c.read32(el3warm.MB_SKIPPED)
                    print("  DONE=0x%08X STATUS=0x%08X APPLIED=%d SKIPPED=%d  ✅"
                          % (done, st_, result["applied"], result["skipped"]))
                    break
                time.sleep(1.0)
            else:
                print("  !! %ds 内未读到 DONE（先别关机；确认触发与写桩，可重跑 --wait-done）"
                      % a.wait_done)
                result["done"] = "TIMEOUT"
    finally:
        out = Path(a.out) if a.out else (
            HERE / ("stage_v71_%s.json" % nonce.hex()))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        print("\n  stage 结果已存 %s" % out)
        try:
            c.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

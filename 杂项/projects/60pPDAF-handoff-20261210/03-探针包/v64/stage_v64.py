#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_v64.py -- v6.4「fill 未触发层级判别只读探针」staging（5 desc / FLAGS=1 / ARM）

⚠ 离线构建阶段不运行本脚本；真正上机（服务模式 2370 + EL3 写桩 PASS）时才用。
⚠ 写入面：①一段 cave（stock 零区 file 0x2200..0x2400，464B）；②4 个 hook 字。
   洞只由运行期 cave 写（本脚本不写洞）。全部易失 DRAM 补丁，电源周期即回滚。

门禁（任一不符 ⇒ abort，零写入）：
  · cave live ∈ {stock 全零, 本包 cave_v64.bin}
  · hook_M/R1/R2/B live ∈ {stock 原字, 本包 b 字}
  · EXP = 现场 live 值；NEW = 本包字节；DESC/NEW/EXP 回读一致后才 ARM。

--min（USB 不稳时）：cave EXP 假设**全零**（仅首次安装/新电源周期有效），
  只读 4 个 hook 现场填 EXP；不回读 cave。若 cave 不是全零（同 boot 二次 stage）⇒ abort。

用法（仓库根执行）：
  .venv-mac/bin/python work/s9port/probe/v64/stage_v64.py --plan-only   # 仅打印计划（离线）
  .venv-mac/bin/python work/s9port/probe/v64/stage_v64.py               # 5 desc + ARM
  .venv-mac/bin/python work/s9port/probe/v64/stage_v64.py --min --wait-done 120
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
META = json.loads((HERE / "build_v64.json").read_text())
CAVE = (HERE / "cave_v64.bin").read_bytes()
DESCS = META["stage"]["descs"]
HOOKS = META["hooks"]
HOLE_PA = int(META["hole"]["pa"], 16)
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (0x4_1A000000, 0x4_1A002000)
HOLE_OFF = {k: int(v["off"], 16) for k, v in META["hole"]["layout"].items()}
HOLES = {k: (HOLE_PA + off, int(v["magic"], 16)) for k, (off, v) in
         ((k, (int(v["off"], 16), v)) for k, v in META["hole"]["layout"].items())}
CAVE_PA = int(META["cave"]["pa"], 16)


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def data_of(name):
    if name == "cave_v64":
        return CAVE
    return bytes.fromhex(HOOKS[name[5:]]["new_le"])


def live_ok_of(name):
    d = next(x for x in DESCS if x["name"] == name)
    ok = {data_of(name).hex(), "00" * d["len"]} if name.startswith("cave") else \
         {data_of(name).hex()}
    if name.startswith("hook_"):
        ok.add(HOOKS[name[5:]]["orig_le"])
    return ok


def build_plan(min_mode=False):
    descs, new = [], bytearray()
    for d in DESCS:
        data = data_of(d["name"])
        assert len(data) == d["len"], (d["name"], len(data), d["len"])
        assert d["src_off"] == len(new), (d["name"], d["src_off"], len(new))
        descs.append(dict(d, data=data))
        new += data
    assert len(new) == META["stage"]["new_total"] == 480 <= 0x400
    assert len(descs) == 5 <= 6
    desc = b"".join(struct.pack("<QII", hx(d["pa"]), d["len"], d["src_off"]) for d in descs)
    return descs, bytes(new), desc


def print_plan(descs, NEW, desc):
    print("=== v6.4 staging 计划（%d desc / NEW=%dB / FLAGS=1 / 窗1 洞）===" %
          (len(descs), len(NEW)))
    for d in descs:
        print("  [%d] %-10s PA %#011x len %3d src_off %3d file %#07x" %
              (d["i"], d["name"], hx(d["pa"]), d["len"], d["src_off"], d["file"]))
    print("  DESC=%s" % desc.hex())
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；MB_FLAGS=1；NEW sha=%s"
          % (WIN0[0], WIN0[1], WIN1[0], WIN1[1],
             __import__("hashlib").sha256(NEW).hexdigest()[:16]))
    for k in ("M", "R1", "R2", "B"):
        h = HOOKS[k]
        print("  hook_%-2s file %#08x: stock %s → %s（b cave）"
              % (k, h["file"], h["orig_le"], h["new_le"]))
    print("  上机顺序：装桩 PASS → stage+ARM → 同 boot 正常模式录 60p（≥30s）→ 电源周期")
    print("            → 服务模式 read_v64.py（判 L2/L3 层级）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-only", action="store_true", help="只打印计划（不连相机）")
    ap.add_argument("--min", action="store_true",
                    help="最小读：cave EXP=全零、只读 4 个 hook 现场（不回读 cave）")
    ap.add_argument("--wait-done", type=int, default=0, help="ARM 后轮询 MB_DONE 秒数")
    ap.add_argument("--no-verify", action="store_true", help="跳过 NEW/EXP/DESC 回读（不推荐）")
    a = ap.parse_args()

    descs, NEW, desc = build_plan(a.min)
    print_plan(descs, NEW, desc)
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

    print("\n=== live 门禁（读；%s）===" % ("--min：cave 假设全零、只读 4 hook" if a.min else "默认：5 desc"))
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        EXP = bytearray()
        for d in descs:
            name = d["name"]
            if a.min and name.startswith("cave"):
                lv = bytes(d["len"])
                print("  %-10s %#011x len %3dB: 假设全零（--min 不读 cave）" % (name, hx(d["pa"]), d["len"]))
            else:
                lv = rd(c, hx(d["pa"]), d["len"], name)
                ok = live_ok_of(name)
                if lv.hex() not in ok:
                    c.close()
                    raise SystemExit("门禁 FAIL：%s %#011x live=%s… 不在允许集合 ⇒ abort"
                                     % (name, hx(d["pa"]), lv.hex()[:32]))
                state = ("stock 全零（将安装）" if not any(lv) else
                         ("已是本包" if lv == d["data"] else "stock 原字（将安装）"))
                print("  %-10s %#011x len %3dB: %s" % (name, hx(d["pa"]), len(lv), state))
            EXP += lv
        EXP = bytes(EXP)
        assert len(EXP) == len(NEW), (len(EXP), len(NEW))

        # 洞现状（只读；不清洞）
        print("  洞现状（4 洞 magic/count）：")
        bad = []
        for k, (pa, magic) in sorted(HOLES.items()):
            v = rd(c, pa, 8, "hole_" + k)
            m, cnt = struct.unpack_from("<II", v, 0)
            print("    0x%04X %-2s magic=%#06x count=%d %s"
                  % (pa & 0xFFFF, k, m, cnt,
                     "（空/旧残留可覆盖）" if m != magic else "!! 已有本包 magic（同 boot 二次 stage？）"))
            if m == magic:
                bad.append(k)
        if bad:
            print("  !! 洞已有本包 magic（%s）⇒ 建议先电源周期再 stage" % ",".join(bad))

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
        print("  NDESC=%d NEW=%dB 邮箱已写（EXP=live%s）"
              % (len(descs), len(NEW), "；--min cave=全零" if a.min else ""))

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
        print("--- ARM ---")
        print("  REQ=%s -> %s" % (hex(req), "ARMED" if req == el3warm.MAGIC else "ARM FAIL"))
        if req != el3warm.MAGIC:
            c.close()
            raise SystemExit("ARM 失败，勿触发；重进服务模式后重试")

        if a.wait_done > 0:
            print("--- 等待 DONE（%ds，期间请触发一次拍照或录 10s 落卡）---" % a.wait_done)
            t0 = time.time()
            while time.time() - t0 < a.wait_done:
                done = c.read32(el3warm.MB_DONE)
                if done == el3warm.DONE:
                    print("  DONE=0x%08X STATUS=0x%08X APPLIED=%d SKIPPED=%d  ✅"
                          % (done, c.read32(el3warm.MB_STATUS),
                             c.read32(el3warm.MB_APPLIED), c.read32(el3warm.MB_SKIPPED)))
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

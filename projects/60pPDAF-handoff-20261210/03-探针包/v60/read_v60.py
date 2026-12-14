#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v60.py -- v6.0「StatPas 入口 + CE 配置写点 双计数」读洞与判读

读洞 PA 0x4_1A000000 + 0x1000..0x1200（H1 0x1000 区 / H2 0x1100 区），判读：
  STATPAS_NOT_CALLED : H1 magic != 0xD1D1 或 count==0  ⇒ 60p 录制全程 Isp_common_StatPas 未被调用
  STATPAS_CALLED     : H1 count>0                      ⇒ 被调用（H1 在函数入口，早于任何门）
  CE_WRITE_RAN       : H1 called 且 H2 count>0          ⇒ 已过入口门并执行 per-strip CE 配置块
                       （cave2 在 BL AD2660 前一条；AD1ED0 也已执行）
  CE_WRITE_NOT_RUN   : H1 called 但 H2 count==0         ⇒ 调用了但入口 4 使能门/desc busy 等早退，
                                                        CE 一个寄存器都没配（"没配"而非"配了没生效"）

⚠ 判读前提：stage_v60 ARM + DONE=0x5A5AA5A5；H1/H2 hook 与 cave 均为本包（脚本会 live 门禁）。
⚠ 洞只读；本脚本零写入。

用法：
  .venv-mac/bin/python work/s9port/probe/v60/read_v60.py --self-test   # 离线自测（不连相机）
  .venv-mac/bin/python work/s9port/probe/v60/read_v60.py               # 服务模式读洞
  .venv-mac/bin/python work/s9port/probe/v60/read_v60.py --raw --label 60p1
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
META = json.loads((HERE / "build_v60.json").read_text())

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE_PA = int(META["hole"]["pa"], 16)
CAVE_PA = int(META["caves"]["merged"]["pa"], 16)
CAVE_LEN = int(META["caves"]["merged"]["len"])
H1_PA = int(META["hooks"]["statpas"]["site_pa"], 16)
H2_PA = int(META["hooks"]["ce_write"]["site_pa"], 16)
H1_STOCK = bytes.fromhex(META["hooks"]["statpas"]["orig_le"])
H1_NEW = bytes.fromhex(META["hooks"]["statpas"]["new_le"])
H2_STOCK = bytes.fromhex(META["hooks"]["ce_write"]["orig_le"])
H2_NEW = bytes.fromhex(META["hooks"]["ce_write"]["new_le"])
CAVE = (HERE / "cave_merged.bin").read_bytes()
assert len(CAVE) == CAVE_LEN

# 洞布局（相对洞基址 0x4_1A000000）
H1D = dict(magic=0x1000, count=0x1004, idx=0x1008, x0=0x1040, x1=0x1080, x30=0x10C0)
H2D = dict(magic=0x1100, count=0x1104, idx=0x1108, x30=0x1140, x8=0x1180, x20=0x11C0)
BEGIN, END = 0x1000, 0x1200
MAGIC_H1, MAGIC_H2 = 0xD1D1, 0xD2D2
IDX_MASK = 7
LR_EXPECT = 0x1_1DD0110          # 0xDD010C bl Isp_common_StatPas 的返回地址


# ================================================================ 解码
def _g4(raw, off):
    return struct.unpack_from("<I", raw, off - BEGIN)[0]


def _g8(raw, off):
    return struct.unpack_from("<Q", raw, off - BEGIN)[0]


def used_slots(count):
    """count 次执行（先 ++ 再 idx=count&7）覆盖的槽。"""
    if count <= 0:
        return []
    if count >= 8:
        return list(range(8))
    return sorted({k & IDX_MASK for k in range(1, count + 1)})


def decode(raw):
    assert len(raw) == END - BEGIN, len(raw)
    d = dict(
        h1=dict(magic=_g4(raw, H1D["magic"]), count=_g4(raw, H1D["count"]),
                idx=_g4(raw, H1D["idx"]), used=[], x0={}, x1={}, x30={}),
        h2=dict(magic=_g4(raw, H2D["magic"]), count=_g4(raw, H2D["count"]),
                idx=_g4(raw, H2D["idx"]), used=[], x30={}, x8={}, x20={}),
    )
    for k in ("h1", "h2"):
        d[k]["used"] = used_slots(d[k]["count"])
    for s in d["h1"]["used"]:
        d["h1"]["x0"][s] = _g8(raw, H1D["x0"] + 8 * s)
        d["h1"]["x1"][s] = _g8(raw, H1D["x1"] + 8 * s)
        d["h1"]["x30"][s] = _g8(raw, H1D["x30"] + 8 * s)
    for s in d["h2"]["used"]:
        d["h2"]["x30"][s] = _g8(raw, H2D["x30"] + 8 * s)
        d["h2"]["x8"][s] = _g8(raw, H2D["x8"] + 8 * s)
        d["h2"]["x20"][s] = _g8(raw, H2D["x20"] + 8 * s)
    return d


# ================================================================ 判读
def judge(d, gate=None):
    """返回 {verdict, label, statpas_called, ce_write_ran, reasons, inconsistent}"""
    gate = gate or {}
    h1, h2 = d["h1"], d["h2"]
    h1_called = h1["magic"] == MAGIC_H1 and h1["count"] > 0
    h2_ran = h2["magic"] == MAGIC_H2 and h2["count"] > 0
    reasons, inconsistent = [], False
    if h2_ran and not h1_called:
        inconsistent = True
        reasons.append("异常：H2 有数据但 H1 无（H1 hook 未装/未生效？两 hook 同一 cave 包）")
    if gate:
        bad = [k for k, v in gate.items() if v is False]
        if bad:
            reasons.append("live 门禁 FAIL：%s（结论要打折）" % ", ".join(bad))
    if not h1_called:
        verdict = "STATPAS_NOT_CALLED"
        label = "60p 录制全程 Isp_common_StatPas 未被调用（H1 magic/count 无效）"
        reasons.append("H1 洞 magic=%#x count=%d（期望 magic=%#x，count>0）"
                       % (h1["magic"], h1["count"], MAGIC_H1))
        if h2_ran:
            reasons.append("但 H2 count=%d 非 0 ⇒ 见上「异常」" % h2["count"])
    elif h2_ran:
        verdict = "CE_WRITE_RAN"
        label = "StatPas 被调用，且 per-strip CE 配置块（AD1ED0/AD2660）执行"
        reasons.append("H1 count=%d（StatPas 调用次数）；H2 count=%d（CE 配置块执行次数）"
                       % (h1["count"], h2["count"]))
    else:
        verdict = "CE_WRITE_NOT_RUN"
        label = "StatPas 被调用，但未走 per-strip CE 配置块（入口 4 使能门/desc busy 等早退）"
        reasons.append("H1 count=%d；H2 count=0（H2 在 BL AD2660 前一条，过门才会到）"
                       % h1["count"])
    # 调用者 LR 交叉核对（H1 x30）
    lrs = sorted(set(d["h1"]["x30"].values()))
    if lrs:
        if lrs == [LR_EXPECT]:
            reasons.append("H1 x30(LR) 全 = %#x == 0xDD010C bl 的返回地址（提交/分派链确认）"
                           % LR_EXPECT)
        else:
            reasons.append("H1 x30(LR) 采样 = %s（期望 %#x；非该值说明另有调用者）"
                           % ([hex(v) for v in lrs[:4]], LR_EXPECT))
    return dict(verdict=verdict, label=label, statpas_called=h1_called,
                ce_write_ran=h2_ran, inconsistent=inconsistent,
                reasons=reasons, h1_count=h1["count"], h2_count=h2["count"])


# ================================================================ 自测
def _mk(c1=0, c2=0, m1=MAGIC_H1, m2=MAGIC_H2, x0base=0x1_17CDA6F8, lr=LR_EXPECT):
    raw = bytearray(END - BEGIN)

    def p32(off, v):
        struct.pack_into("<I", raw, off - BEGIN, v & 0xFFFFFFFF)

    def p64(off, v):
        struct.pack_into("<Q", raw, off - BEGIN, v & 0xFFFFFFFFFFFFFFFF)
    p32(H1D["magic"], m1)
    p32(H1D["count"], c1)
    p32(H1D["idx"], c1 & IDX_MASK)
    p32(H2D["magic"], m2)
    p32(H2D["count"], c2)
    p32(H2D["idx"], c2 & IDX_MASK)
    for k in range(1, c1 + 1):
        s = k & IDX_MASK
        p64(H1D["x0"] + 8 * s, x0base)
        p64(H1D["x1"] + 8 * s, 0x1_16E5B000 + k)
        p64(H1D["x30"] + 8 * s, lr)
    for k in range(1, c2 + 1):
        s = k & IDX_MASK
        p64(H2D["x30"] + 8 * s, 0x1_00CF0354)
        p64(H2D["x8"] + 8 * s, k & 7)
        p64(H2D["x20"] + 8 * s, 0x1_17B74400 + k * 0x100)
    return bytes(raw)


def self_test():
    print("=== read_v60 self-test（离线，不连相机）===")
    ok = fail = 0

    def ck(name, cond):
        nonlocal ok, fail
        if cond:
            ok += 1
            print("  [PASS]", name)
        else:
            fail += 1
            print("  [FAIL]", name)

    d = decode(_mk(0, 0))
    j = judge(d)
    ck("1 两 count=0 ⇒ STATPAS_NOT_CALLED", j["verdict"] == "STATPAS_NOT_CALLED"
       and not j["statpas_called"] and not j["ce_write_ran"])
    d = decode(_mk(3, 0))
    j = judge(d)
    ck("2 H1=3/H2=0 ⇒ STATPAS_CALLED + CE_WRITE_NOT_RUN",
       j["verdict"] == "CE_WRITE_NOT_RUN" and j["statpas_called"]
       and not j["ce_write_ran"] and j["h1_count"] == 3)
    d = decode(_mk(4, 9))
    j = judge(d)
    ck("3 H1=4/H2=9 ⇒ CE_WRITE_RAN", j["verdict"] == "CE_WRITE_RAN"
       and j["statpas_called"] and j["ce_write_ran"] and j["h2_count"] == 9)
    d = decode(_mk(c1=0, c2=1, m1=0xDEAD))
    j = judge(d)
    ck("4 H1 magic 坏 + H2 有数据 ⇒ NOT_CALLED + inconsistent",
       j["verdict"] == "STATPAS_NOT_CALLED" and j["inconsistent"])
    d = decode(_mk(9, 0))
    j = judge(d)
    ck("5 count=9 ⇒ used=8 槽 / idx=1 / LR 交叉核对命中",
       d["h1"]["used"] == list(range(8)) and d["h1"]["idx"] == 1
       and any("== 0xDD010C" in r for r in j["reasons"]))
    d = decode(_mk(3, 0, lr=0x1_12345678))
    j = judge(d)
    ck("6 LR 非期望 ⇒ reasons 提示另有调用者",
       any("另有调用者" in r for r in j["reasons"]))
    raw = _mk(2, 2)
    d = decode(raw)
    ck("7 解码字段值（H1 x0/x30 槽1 / H2 x8/x20 槽1）",
       d["h1"]["x0"][1] == 0x1_17CDA6F8 and d["h1"]["x30"][1] == LR_EXPECT
       and d["h2"]["x8"][1] == 1 and d["h2"]["x20"][1] == 0x1_17B74400 + 0x100)
    ck("8 used_slots：0/1/3/8/9", used_slots(0) == [] and used_slots(1) == [1]
       and used_slots(3) == [1, 2, 3] and used_slots(8) == list(range(8))
       and used_slots(9) == list(range(8)))
    ck("9 json 判读标签齐全（4 个）",
       all(k in json.dumps(META["judge"]) for k in
           ("STATPAS_NOT_CALLED", "STATPAS_CALLED", "CE_WRITE_RAN", "CE_WRITE_NOT_RUN")))
    j = judge(decode(_mk(1, 1)), gate={"cave": False})
    ck("10 live 门禁 FAIL 进入 reasons",
       any("live 门禁 FAIL" in r for r in j["reasons"]))
    ck("11 read 范围 = 0x1000..0x1200（洞窗长度 0x200）",
       META["hole"]["read_range"] == [0x1000, 0x1200] and len(_mk(0, 0)) == 0x200)
    print("\n=== self-test：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


# ================================================================ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="", help="把结果另存 read_v60_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    ap.add_argument("--no-live", action="store_true", help="跳过 cave/hook live 门禁回读")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    import el3warm  # 延迟导入：--self-test 不碰 USB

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
                raise SystemExit("read timeout %#x %s（读失败≠内容不一致）" % (x, tag))
            x += 4
        off = pa - start
        return bytes(buf[off:off + n])

    cam = el3warm.Cam(cap48=4000)
    cam.pace = 0.01
    try:
        print("=== live 门禁（v6.0：cave_merged + 两 hook）===")
        gate = {}
        if not a.no_live:
            lv = rd(cam, CAVE_PA, CAVE_LEN, "cave")
            gate["cave"] = lv == CAVE
            print("  cave_merged %#011x len %d: %s"
                  % (CAVE_PA, CAVE_LEN, "OK(本包)" if gate["cave"] else "!! 非本包（未装/被覆盖）"))
            h1l = rd(cam, H1_PA, 4, "hook_statpas")
            gate["hook_statpas"] = h1l == H1_NEW
            print("  hook_statpas %#011x file 0xCEEE80: %s %s"
                  % (H1_PA, h1l.hex(),
                     "OK(b→cave1)" if gate["hook_statpas"] else
                     ("stock（未装）" if h1l == H1_STOCK else "!! 未知")))
            h2l = rd(cam, H2_PA, 4, "hook_ce_write")
            gate["hook_ce_write"] = h2l == H2_NEW
            print("  hook_ce_write %#011x file 0xCF0380: %s %s"
                  % (H2_PA, h2l.hex(),
                     "OK(b→cave2)" if gate["hook_ce_write"] else
                     ("stock（未装）" if h2l == H2_STOCK else "!! 未知")))

        raw = rd(cam, HOLE_PA + BEGIN, END - BEGIN, "hole")
        if a.raw:
            print("\nraw hole %#x + %#x..%#x: %s" % (HOLE_PA, BEGIN, END, raw.hex()))
        d = decode(raw)
        j = judge(d, gate)
        print("\n=== 读洞 PA %#x + %#x..%#x ===" % (HOLE_PA, BEGIN, END))
        for k, tag in (("h1", "H1 StatPas 入口"), ("h2", "H2 CE 配置写点")):
            x = d[k]
            print("  %s: magic=%#x count=%d idx=%d 覆盖槽=%s %s"
                  % (tag, x["magic"], x["count"], x["idx"], x["used"],
                     "（已执行）" if ((x["magic"] == (MAGIC_H1 if k == "h1" else MAGIC_H2))
                                     and x["count"] > 0) else "（未执行）"))
        if d["h1"]["used"]:
            print("  %-3s %-18s %-18s %-18s" % ("槽", "x0(ctx)", "x1", "x30(LR)"))
            for s in d["h1"]["used"]:
                print("  %-3d %-18#x %-18#x %-18#x"
                      % (s, d["h1"]["x0"][s], d["h1"]["x1"][s], d["h1"]["x30"][s]))
        if d["h2"]["used"]:
            print("  %-3s %-18s %-18s %-18s" % ("槽", "x30(LR)", "x8(strip组)", "x20(desc)"))
            for s in d["h2"]["used"]:
                print("  %-3d %-18#x %-18#x %-18#x"
                      % (s, d["h2"]["x30"][s], d["h2"]["x8"][s], d["h2"]["x20"][s]))
        print("\n=== 判读 ===")
        print("  verdict = %s" % j["verdict"])
        print("  %s" % j["label"])
        for r in j["reasons"]:
            print("  · %s" % r)
        snap = dict(label=a.label, gate=gate, decode={
            "h1": {k: v for k, v in d["h1"].items()},
            "h2": {k: v for k, v in d["h2"].items()}}, judge=j)
        out = HERE / ("read_v60%s.json" % ("_" + a.label if a.label else ""))
        out.write_text(json.dumps(snap, ensure_ascii=False, indent=1))
        print("\n  结果已存 %s" % out)
        return 0
    finally:
        try:
            cam.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

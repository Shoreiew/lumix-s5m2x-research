#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v66.py -- v6.6「drive 描述符指针现场采样」判读：SDM10 判定 + G2 门输入字节 + 缺字节表

用法（仓库根执行；服务模式 2370；本轮 60p 录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v66/read_v66.py
  .venv-mac/bin/python work/s9port/probe/v66/read_v66.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v66/read_v66.py --self-test   # 离线自测

只读对象：
  live 门禁  cave_v66（file 0x2080, 308B）+ hook_H（file 0x9782C0: stock dc2c0014 / 本包 b 7027da17）
             上下文：0x983630 首条 cmp x0,#0（f100001f）
  洞 0x1E80  magic 0xDFDF / count / idx=count&7
             0x1E90+idx*8 = x0（drive 描述符指针） 0x1ED0+idx*8 = x1（输出缓冲）
             0x1F10+idx*8 = x30(LR=调用点+4)        0x1F50+idx*8 = 几何 8B
                 lo u32 = +8E | +8A<<8 | +8B<<16 | +8C<<24
                 hi u32 = +8D | +A2<<8 | +B0<<16 | +A0<<24
             0x1F90+idx*4 = class（1=x0==SDM10；2=x0 在 SDM 描述符页；0=其它）

判读码（互斥主判）：
  DRIVE_DESC_IS_SDM10 : G2 链（LR==0x89B748）样本里 x0 == 0x1_1EAF9F60 ⇒ 60p desc 构建消费的就是 SDM10
  OTHER_SDM_SLOT      : G2 链样本命中 SDM 表其它 23 项之一（报 id/slot/file）或 x0 在 SDM 描述符页
  GEOM_FIELDS         : 每样本 +8E/+A2/+B0/+8A..+8D/+A0 与 stock/h1v3 对照 + G2 两道门结论
  PROBE_NOT_INSTALLED / PROBE_NOT_TRIGGERED：安装/触发门禁未过

输出：8 组（槽 0..7；首写槽 1，槽 0 等第 8 次）ptr / LR / +8E / +A2 / +B0 / +8A..+8D / +A0 /
      class / 指针所属区间；并给"缺哪些字节"（file 偏移 + 当前值→h1v3 期望值）。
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
META = json.loads((HERE / "build_v66.json").read_text())
CAVE = (HERE / "cave_v66.bin").read_bytes()

APP_PA = int(META["app"]["pa"], 16)
APP_VA = int(META["app"]["va"], 16)
CAVE_PA = int(META["cave"]["pa"], 16)
HOLE_PA = int(META["hole"]["pa"], 16)
H0 = int(META["hole"]["off"], 16)
MAGIC = int(META["hole"]["magic"], 16)
SITE = META["site"]
SDM = META["sdm"]
SDM10_VA = int(SDM["sdm10"]["va"], 16)
SDM10_PA = int(SDM["sdm10"]["pa"], 16)
SDM10_FILE = int(SDM["sdm10"]["file"], 16)
PAGE_LO = int(SDM["page"][0], 16)
PAGE_HI = int(SDM["page"][1], 16)
G2_LR = int(SITE["g2_chain_caller"]["ret_va"], 16)
COPY_HEAD = int(SITE["copy"]["head_word"], 16)

# 洞布局（相对 0x1E80）
OFF = dict(magic=0x000, count=0x004, idx=0x008,
           x0_ring=0x010, x1_ring=0x050, lr_ring=0x090, geom_ring=0x0D0, class_ring=0x110)
HOLE_LEN = 0x130
ENTRIES = {int(e["va"], 16): e for e in SDM["entries"]}
STOCK = SDM["stock"]
H1V3 = SDM["h1v3"]
# LR → 调用者标签（xref 站点 +4 = bl 的返回地址）
LR_NAMES = {int(SITE["g2_chain_caller"]["ret_va"], 16): "G2 desc 构建链（0x89B744 bl → 0x89B748）"}
for _f in SITE["xref_bl"]:
    _ret = APP_VA + int(_f, 16) + 4
    LR_NAMES.setdefault(_ret, "0x9782C0 其它调用者（site file %s）" % _f)


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def _g4(raw, off):
    return struct.unpack_from("<I", raw, off)[0]


def _g8(raw, off):
    return struct.unpack_from("<Q", raw, off)[0]


def used_slots(count, mask=7):
    if count <= 0:
        return []
    if count >= mask + 1:
        return [(k, k & mask) for k in range(count - mask, count + 1)]
    return [(k, k & mask) for k in range(1, count + 1)]


def slot_of(count, mask=7):
    return count & mask if count > 0 else None


def decode(raw):
    count = _g4(raw, OFF["count"])
    d = dict(magic=_g4(raw, OFF["magic"]), count=count, idx=_g4(raw, OFF["idx"]),
             x0_ring=[_g8(raw, OFF["x0_ring"] + 8 * i) for i in range(8)],
             x1_ring=[_g8(raw, OFF["x1_ring"] + 8 * i) for i in range(8)],
             lr_ring=[_g8(raw, OFF["lr_ring"] + 8 * i) for i in range(8)],
             geom_ring=[(_g4(raw, OFF["geom_ring"] + 8 * i),
                         _g4(raw, OFF["geom_ring"] + 8 * i + 4)) for i in range(8)],
             class_ring=[_g4(raw, OFF["class_ring"] + 4 * i) for i in range(8)])
    return d


def split_geom(lo, hi):
    return dict(f8e=lo & 0xFF, f8a=(lo >> 8) & 0xFF, f8b=(lo >> 16) & 0xFF, f8c=(lo >> 24) & 0xFF,
                f8d=hi & 0xFF, a2=(hi >> 8) & 0xFF, b0=(hi >> 16) & 0xFF, a0=(hi >> 24) & 0xFF)


def interval_of(va):
    """指针所属区间描述。"""
    if va == 0:
        return "NULL"
    if va == SDM10_VA:
        return "SDM10（id10/slot10，file %#x / PA %#x）★我们修改的目标" % (SDM10_FILE, SDM10_PA)
    e = ENTRIES.get(va)
    if e:
        return "SDM 表 slot%d/id%d（file %s）" % (e["slot"], e["id"], e["file"])
    if PAGE_LO <= va < PAGE_HI:
        return "SDM 描述符页（0x%X..0x%X，非 24 项之一）" % (PAGE_LO, PAGE_HI)
    if (va >> 28) == 0x11:
        return "其它 0x1_… 空间（非 SDM 描述符）"
    return "非 0x1_ 空间（高 4bit=%#x）" % (va >> 28)


def gate_verdict(g):
    """按 deep_g2_desc_source §3.2 判 G2 对 desc[0..3] 的结果。"""
    if g["f8e"] == 0:
        return "CLEAR_ALL", "desc[0..3] 清 0：输入 +0x00（描述符 +0x8E）=0 ⇒ 0x7F2C28 全清（G2 会清 ctx+0x3C..3F）"
    if g["a2"] == 0 or g["b0"] == 0:
        return "CLEAR_ALL_GATE", ("desc[0..3] 清 0：+0x8E=1 但几何分母 +0xA2=%d/+0xB0=%d 有 0 ⇒ "
                                 "udiv 除 0 ⇒ desc[8]=desc[0x10]=0 ⇒ 0x7F2968 b.ls 全清（只改 +0x8E 不够）"
                                 % (g["a2"], g["b0"]))
    return "PASS_DATA", "+0x8E≠0 且 +0xA2/+0xB0≠0 ⇒ 数据层两门可过（运行期几何值 >0x3F 时 desc[0..3]=1111）"


def match_h1v3(g):
    keys = ["f8a", "f8b", "f8c", "f8d", "f8e", "a2", "b0"]
    return all(g[k] == H1V3[k] for k in keys)


def match_stock(g):
    keys = ["f8a", "f8b", "f8c", "f8d", "f8e", "a2", "b0", "a0"]
    return all(g[k] == STOCK[k] for k in keys)


def missing_bytes(g):
    """以 SDM10 file 为基准，列出与 h1v3 canonical 不同的字节（仅本包采到的字段）。"""
    out = []
    specs = [("+0x8A", "f8a", SDM10_FILE + 0x8A), ("+0x8B", "f8b", SDM10_FILE + 0x8B),
             ("+0x8C", "f8c", SDM10_FILE + 0x8C), ("+0x8D", "f8d", SDM10_FILE + 0x8D),
             ("+0x8E", "f8e", SDM10_FILE + 0x8E),
             ("+0xA2(u16 low)", "a2", SDM10_FILE + 0xA2),
             ("+0xB0(u16 low)", "b0", SDM10_FILE + 0xB0),
             ("+0xA0", "a0", SDM10_FILE + 0xA0)]
    for name, key, f in specs:
        if g[key] != H1V3[key]:
            out.append(dict(field=name, file=hex(f), cur=g[key], want=H1V3[key]))
    return out


def judge(dec, gate=None):
    gate = gate or {}
    reasons = []
    count = dec["count"]
    installed = (dec["magic"] == MAGIC and gate.get("cave", True) and gate.get("hook_H", True))
    slots = used_slots(count, 7)
    written = {s for _, s in slots}
    samples = []
    for s in range(8):
        if s not in written:
            continue
        x0 = dec["x0_ring"][s]
        g = split_geom(*dec["geom_ring"][s])
        gr, gtxt = gate_verdict(g)
        samples.append(dict(slot=s, x0=hex(x0), x0_int=x0, x1=hex(dec["x1_ring"][s]),
                            lr=hex(dec["lr_ring"][s]), lr_name=LR_NAMES.get(dec["lr_ring"][s], "未知"),
                            geom=g, gate=gr, gate_text=gtxt, interval=interval_of(x0),
                            cls=dec["class_ring"][s],
                            h1v3=match_h1v3(g), stock=match_stock(g)))
    g2 = [s for s in samples if s["lr"] == hex(G2_LR)]
    refs = dict(count=count, idx=dec["idx"], slot_of_latest=slot_of(count),
                samples=samples, g2_samples=len(g2),
                g2_latest=(g2[-1] if g2 else None))
    codes, flags = {}, {}

    if not installed:
        return dict(level="PROBE_NOT_INSTALLED", codes=codes, flags=flags, refs=refs,
                    reasons=["!! live 门禁未全过：cave=%s hook_H=%s magic=%#x（期望 %#x）"
                             % (gate.get("cave"), gate.get("hook_H"), dec["magic"], MAGIC)],
                    conclusion="探针未完整安装（cave/hook live 门禁失败或 magic 不符）⇒ 本轮洞数据不可用；"
                               "先确认 stage/ARM/DONE 与电源周期")
    if count == 0:
        return dict(level="PROBE_NOT_TRIGGERED", codes=codes, flags=flags, refs=refs,
                    reasons=["洞 magic=%#x 正确但 count=0：0x9782C0 入口本轮 0 次执行" % dec["magic"]],
                    conclusion="drive 描述符拷贝存根 0x9782C0 未被调用（60p 录制未触发 desc 构建 / "
                               "未到 0x89B560 链）⇒ 先确认本轮确实录了 60p 且到首屏/录制态")

    # ---- 主判 ----
    sd10 = [s for s in g2 if s["x0_int"] == SDM10_VA]
    other = [s for s in g2 if s["x0_int"] != SDM10_VA and (s["x0_int"] in ENTRIES
                                                           or PAGE_LO <= s["x0_int"] < PAGE_HI)]
    if not g2 and samples:  # 无 G2 链样本时用全部样本旁证（标注）
        sd10 = [s for s in samples if s["x0_int"] == SDM10_VA]
        other = [s for s in samples if s["x0_int"] != SDM10_VA and (s["x0_int"] in ENTRIES
                                                                   or PAGE_LO <= s["x0_int"] < PAGE_HI)]
    codes["DRIVE_DESC_IS_SDM10"] = bool(sd10)
    codes["OTHER_SDM_SLOT"] = bool(other) and not codes["DRIVE_DESC_IS_SDM10"]
    target = (sd10 or g2 or samples)[-1] if (sd10 or g2 or samples) else None
    if target is not None:
        g = target["geom"]
        codes["GEOM_FIELDS"] = dict(**g, gate=target["gate"], gate_text=target["gate_text"],
                                    h1v3=target["h1v3"], stock=target["stock"],
                                    missing=missing_bytes(g) if target["x0_int"] == SDM10_VA else [])
        flags["GEOM_H1V3"] = target["h1v3"]
        flags["GEOM_STOCK"] = target["stock"]
        flags["GEOM_MISSING_N"] = len(codes["GEOM_FIELDS"]["missing"])
    flags["HAS_G2_SAMPLES"] = bool(g2)
    flags["HAS_SDM10_ANY"] = any(s["x0_int"] == SDM10_VA for s in samples)
    flags["N_SAMPLES"] = len(samples)

    # ---- 结论 ----
    if codes["DRIVE_DESC_IS_SDM10"]:
        s = sd10[-1]
        level = "DRIVE_DESC_IS_SDM10"
        g = s["geom"]
        if match_h1v3(g):
            conclusion = ("★ G2 链（LR=0x%X）拿到的 drive 描述符就是 SDM10（VA 0x%X / PA 0x%X），"
                          "且 +0x8E/+0xA2/+0xB0/+0x8A..+0x8D/+0xA0 已等于 h1v3 canonical ⇒ "
                          "数据补丁运行期已生效（G2 数据层应放行 desc[0..3]）；若 G2 仍清则问题在几何值/"
                          "其它清理者，不在数据缺失" % (G2_LR, SDM10_VA, SDM10_PA))
        else:
            mb = missing_bytes(g)
            conclusion = ("★ G2 链（LR=0x%X）拿到的 drive 描述符就是 SDM10（VA 0x%X / PA 0x%X），"
                          "但字段仍为 %s ⇒ 缺 %d 个字节：%s；G2 结论=%s"
                          % (G2_LR, SDM10_VA, SDM10_PA,
                             "stock 原值" if s["stock"] else "部分补丁", len(mb),
                             ", ".join("%s@file %s %#04x→%#04x" % (m["field"], m["file"], m["cur"], m["want"])
                                       for m in mb), s["gate"]))
        reasons.append("G2 链样本 %d 组；x0=%s；LR=%s"
                       % (len(g2), [s["x0"] for s in g2], [s["lr"] for s in g2]))
    elif codes["OTHER_SDM_SLOT"]:
        level = "OTHER_SDM_SLOT"
        s = other[-1]
        conclusion = ("✗ G2 链拿到的不是 SDM10，而是 %s ⇒ [ctx+0x1B0] 未指向被修改的 SDM10"
                      "（最可能 T0[46] 仍=7→id7/slot12 或 0xFFFF 回退描述符 id4/slot5；"
                      "或 h1v3 五件套未在同 boot 生效）" % s["interval"])
        reasons.append("命中槽=%d x0=%s（%s）gate=%s"
                       % (s["slot"], s["x0"], s["interval"], s["gate"]))
    else:
        level = "OTHER_PTR"
        conclusion = ("? 采样里的 drive 描述符指针未命中 SDM 表 24 项（见样本区间）；"
                      "若 HAS_G2_SAMPLES=0 说明 G2 链本轮未采样")
    if not g2:
        reasons.append("!! 无 LR==0x%X 的 G2 链样本（count=%d，样本 LR=%s）"
                       % (G2_LR, count, [s["lr"] for s in samples]))
    reasons.append("0x9782C0 入口执行 %d 次；idx=%d；最新槽=%d；样本槽=%s"
                   % (count, dec["idx"], slot_of(count), [s["slot"] for s in samples]))
    for s in samples:
        reasons.append("槽%d x0=%s（%s）LR=%s[%s] +8E=%d +A2=%d +B0=%d 8A..8D=%02x%02x%02x%02x A0=%02x "
                       "class=%d ⇒ %s"
                       % (s["slot"], s["x0"], s["interval"], s["lr"], s["lr_name"],
                          s["geom"]["f8e"], s["geom"]["a2"], s["geom"]["b0"],
                          s["geom"]["f8a"], s["geom"]["f8b"], s["geom"]["f8c"], s["geom"]["f8d"],
                          s["geom"]["a0"], s["cls"], s["gate"]))
    return dict(level=level, conclusion=conclusion, codes=codes, flags=flags, refs=refs,
                reasons=reasons)


# ================================================================ 自测
DESC_VA = 0x1_1EAF9F60
OTHER_VA = 0x1_1EAF9A20          # SDM 表 slot7/id7（stock +8E=0）
NONSDM_VA = 0x1_16001000


def _mk_raw(count=3, xs=None, lrs=None, geoms=None, classes=None, x1s=None):
    raw = bytearray(HOLE_LEN)
    struct.pack_into("<III", raw, OFF["magic"], MAGIC, count, count & 7)
    xs = xs or [DESC_VA] * count
    lrs = lrs or [G2_LR] * count
    x1s = x1s or [0x1_16001200] * count
    geoms = geoms or [(0x00000101, 0x0F0D0801)] * count
    classes = classes or [1] * count
    for k in range(count):
        s = (k + 1) & 7
        struct.pack_into("<Q", raw, OFF["x0_ring"] + 8 * s, xs[k % len(xs)])
        struct.pack_into("<Q", raw, OFF["x1_ring"] + 8 * s, x1s[k % len(x1s)])
        struct.pack_into("<Q", raw, OFF["lr_ring"] + 8 * s, lrs[k % len(lrs)])
        struct.pack_into("<II", raw, OFF["geom_ring"] + 8 * s, *geoms[k % len(geoms)])
        struct.pack_into("<I", raw, OFF["class_ring"] + 4 * s, classes[k % len(classes)])
    return bytes(raw)


def self_test():
    print("=== read_v66.py 自测（离线）===")
    ok = fail = 0

    def ck(name, cond, detail=""):
        nonlocal ok, fail
        detail = "" if detail == "" else str(detail)
        if cond:
            ok += 1
        else:
            fail += 1
        print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))

    g = dict(cave=True, hook_H=True)
    # 1) 解码
    d = decode(_mk_raw(count=3))
    ck("解码 magic=0xDFDF / count=3 / idx=3", d["magic"] == MAGIC and d["count"] == 3 and d["idx"] == 3)
    ck("解码 x0 ring 槽1=SDM10、最新槽3=SDM10",
       d["x0_ring"][1] == DESC_VA and d["x0_ring"][3] == DESC_VA)
    ck("解码 geom 槽3 lo=0x00000101 hi=0x0F0D0801",
       d["geom_ring"][3] == (0x00000101, 0x0F0D0801))
    ck("解码 class 槽3=1", d["class_ring"][3] == 1)
    # 2) ring 语义（count 先 ++ 再 idx；首写槽 1）
    ck("used_slots(3)=[(1,1),(2,2),(3,3)]", used_slots(3) == [(1, 1), (2, 2), (3, 3)])
    ck("used_slots(9) 覆盖 8 槽", len(used_slots(9)) == 8 and used_slots(9)[-1] == (9, 1))
    # 3) SDM10 + h1v3：主判 IS_SDM10
    j = judge(d, g)
    ck("IS_SDM10：level=DRIVE_DESC_IS_SDM10", j["level"] == "DRIVE_DESC_IS_SDM10")
    ck("IS_SDM10：GEOM_FIELDS 存在且 GEOM_H1V3=True（无缺字节）",
       "GEOM_FIELDS" in j["codes"] and j["flags"]["GEOM_H1V3"] is True
       and j["codes"]["GEOM_FIELDS"]["missing"] == [])
    ck("IS_SDM10 结论含「数据补丁运行期已生效」", "数据补丁运行期已生效" in j["conclusion"])
    ck("GEOM gate=PASS_DATA（A2/B0 非 0）", j["codes"]["GEOM_FIELDS"]["gate"] == "PASS_DATA")
    # 4) SDM10 + stock（全 0）⇒ 缺字节表非空（+8A/+8D/+8E/+A2/+B0/+A0 = 6 项）
    d2 = decode(_mk_raw(count=2, geoms=[(0, 0)]))
    j2 = judge(d2, g)
    mb = j2["codes"]["GEOM_FIELDS"]["missing"]
    fields = [m["field"] for m in mb]
    ck("SDM10+stock：缺字节含 +0x8E/+0xA2/+0xB0",
       all(f in fields for f in ["+0x8E", "+0xA2(u16 low)", "+0xB0(u16 low)"]), fields)
    ck("SDM10+stock：缺 6 项（8A/8D/8E/A2/B0/A0）", len(mb) == 6, len(mb))
    ck("SDM10+stock：gate=CLEAR_ALL（+8E=0）",
       j2["codes"]["GEOM_FIELDS"]["gate"] == "CLEAR_ALL")
    ck("SDM10+stock：结论含「就是 SDM10」+「缺」", "就是 SDM10" in j2["conclusion"]
       and "缺 6 个字节" in j2["conclusion"])
    # 5) 只补 +8E（A2/B0=0）⇒ CLEAR_ALL_GATE（几何除 0）
    gonly = dict(f8e=1, f8a=0, f8b=0, f8c=0, f8d=0, a2=0, b0=0, a0=0)
    lo = gonly["f8e"] | gonly["f8a"] << 8 | gonly["f8b"] << 16 | gonly["f8c"] << 24
    hi = gonly["f8d"] | gonly["a2"] << 8 | gonly["b0"] << 16 | gonly["a0"] << 24
    j3 = judge(decode(_mk_raw(count=1, geoms=[(lo, hi)])), g)
    ck("只补 +8E：gate=CLEAR_ALL_GATE（几何 udiv 除 0 仍清）",
       j3["codes"]["GEOM_FIELDS"]["gate"] == "CLEAR_ALL_GATE"
       and "只改 +0x8E 不够" in j3["codes"]["GEOM_FIELDS"]["gate_text"])
    # 6) 非 SDM10 槽 ⇒ OTHER_SDM_SLOT
    j4 = judge(decode(_mk_raw(count=2, xs=[OTHER_VA], geoms=[(0, 0)], classes=[2])), g)
    ck("OTHER_SDM_SLOT：命中 id7/slot7", j4["level"] == "OTHER_SDM_SLOT"
       and "slot7/id7" in j4["conclusion"])
    ck("OTHER_SDM_SLOT：结论含 T0[46]", "T0[46]" in j4["conclusion"])
    # 7) 非 SDM 指针（0x1_16…）⇒ OTHER_PTR
    j5 = judge(decode(_mk_raw(count=1, xs=[NONSDM_VA], classes=[0])), g)
    ck("OTHRE_PTR：非 SDM 表指针 ⇒ OTHER_PTR", j5["level"] == "OTHER_PTR")
    # 8) 无 G2 链样本（LR 全其它）⇒ 用全部样本旁证 + 提示
    j6 = judge(decode(_mk_raw(count=2, lrs=[0x1_16ABCDE4])), g)
    ck("无 G2 链样本：level 仍判 IS_SDM10（旁证）且 reasons 含提示",
       j6["level"] == "DRIVE_DESC_IS_SDM10" and any("无 LR" in r for r in j6["reasons"]))
    ck("HAS_G2_SAMPLES=False", j6["flags"]["HAS_G2_SAMPLES"] is False)
    # 9) count=0 / magic 错 / 门禁失败
    ck("count=0 ⇒ PROBE_NOT_TRIGGERED",
       judge(decode(_mk_raw(count=0)), g)["level"] == "PROBE_NOT_TRIGGERED")
    raw_bad = bytearray(_mk_raw(count=1))
    struct.pack_into("<I", raw_bad, 0, 0xDEAD)
    ck("magic 错 ⇒ PROBE_NOT_INSTALLED",
       judge(decode(bytes(raw_bad)), g)["level"] == "PROBE_NOT_INSTALLED")
    ck("hook 门禁失败 ⇒ PROBE_NOT_INSTALLED",
       judge(decode(_mk_raw(count=1)), dict(cave=True, hook_H=False))["level"] == "PROBE_NOT_INSTALLED")
    # 10) 常量/门禁/区间
    ck("SDM10 常量：VA/PA/file = 0x1_1EAF9F60/0x4_1EAF9F60/0x20C3F60",
       SDM10_VA == 0x1_1EAF9F60 and SDM10_PA == 0x4_1EAF9F60 and SDM10_FILE == 0x20C3F60)
    ck("G2 链 LR 常量 = 0x89B748", G2_LR == APP_VA + 0x89B748)
    ck("0x983630 首条镜像常量 = cmp x0,#0", COPY_HEAD == 0xF100001F)
    ck("洞布局偏移 = spec 紧凑布局（0x10/0x50/0x90/0xD0/0x110）",
       [OFF["x0_ring"], OFF["x1_ring"], OFF["lr_ring"], OFF["geom_ring"], OFF["class_ring"]]
       == [0x10, 0x50, 0x90, 0xD0, 0x110])
    ck("SDM 表 24 项 / SDM10 为 slot10",
       len(SDM["entries"]) == 24 and ENTRIES[SDM10_VA]["slot"] == 10)
    ck("live 允许集合：hook 含 stock 与 本包 b",
       SITE["stock_le"] == "dc2c0014" and SITE["new_le"] == "7027da17"
       and SITE["new_le"] in SITE["live_ok"])
    ck("interval_of：SDM10 / id7 / 其它 0x1_ / NULL",
       "SDM10" in interval_of(DESC_VA) and "slot7/id7" in interval_of(OTHER_VA)
       and "其它 0x1_" in interval_of(NONSDM_VA) and interval_of(0) == "NULL")
    print("=== 结果：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


# ================================================================ 上机判读
def live_rd(cam, pa, n, tag="", tries=6):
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="", help="另存 read_v66_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    import el3warm
    cam = el3warm.Cam(cap48=4000)
    cam.pace = 0.01
    snap = dict(label=a.label, version="v6.6")
    try:
        print("=== live 门禁（cave_v66 + hook_H + 0x983630 上下文）===")
        gate = {}
        lv = live_rd(cam, CAVE_PA, len(CAVE), "cave")
        gate["cave"] = lv == CAVE or not any(lv)
        print("  cave_v66  %#011x len %d: %s" % (CAVE_PA, len(CAVE),
              "OK(本包)" if lv == CAVE else ("stock 全零（未安装）" if not any(lv) else "!! 非本包")))
        lv = live_rd(cam, APP_PA + int(SITE["file"], 16), 4, "hook_H")
        gate["hook_H"] = lv.hex() == SITE["new_le"]
        print("  hook_H    file 0x%06X: %s %s" % (int(SITE["file"], 16), lv.hex(),
              "OK(本包 b)" if gate["hook_H"] else
              ("stock（未装）" if lv.hex() == SITE["stock_le"] else "!! 未知值")))
        v = live_rd(cam, APP_PA + int(SITE["copy"]["file"], 16), 4, "copy_head")
        print("  0x983630  file 0x%06X: %s（期望 %08x cmp x0,#0）"
              % (int(SITE["copy"]["file"], 16), v.hex(), COPY_HEAD))

        print("\n=== 洞（PA %#x，偏移 %#x..%#x）===" % (HOLE_PA + H0, H0, H0 + HOLE_LEN))
        raw = live_rd(cam, HOLE_PA + H0, HOLE_LEN, "hole")
        if a.raw:
            print("  raw: %s" % raw.hex())
        dec = decode(raw)
        j = judge(dec, gate)
        r = j["refs"]
        print("  magic=%#06x count=%d idx=%d  样本槽=%s"
              % (dec["magic"], dec["count"], dec["idx"],
                 [s["slot"] for s in r["samples"]]))
        print("\n  --- 8 组样本（首写槽 1；槽 0 要等第 8 次）---")
        for s in r["samples"]:
            g = s["geom"]
            print("  [%d] x0=%#x  区间=%s" % (s["slot"], s["x0_int"], s["interval"]))
            print("       LR=%#x（%s）  x1=%#x  class=%d"
                  % (int(s["lr"], 16), s["lr_name"], int(s["x1"], 16), s["cls"]))
            print("       +8E=%d  +A2=%d  +B0=%d  +8A..+8D=%02x %02x %02x %02x  +A0=%02x"
                  % (g["f8e"], g["a2"], g["b0"], g["f8a"], g["f8b"], g["f8c"], g["f8d"], g["a0"]))
            print("       G2 门 ⇒ %s（%s）；h1v3=%s stock=%s"
                  % (s["gate"], s["gate_text"], s["h1v3"], s["stock"]))
        print("\n=== 判读码 ===")
        print("  DRIVE_DESC_IS_SDM10 = %s" % j["codes"].get("DRIVE_DESC_IS_SDM10"))
        print("  OTHER_SDM_SLOT      = %s" % j["codes"].get("OTHER_SDM_SLOT"))
        gf = j["codes"].get("GEOM_FIELDS")
        print("  GEOM_FIELDS         = %s" % ("(见下)" if gf else None))
        if gf:
            print("       +8E=%d +A2=%d +B0=%d 8A..8D=%02x%02x%02x%02x A0=%02x gate=%s"
                  % (gf["f8e"], gf["a2"], gf["b0"], gf["f8a"], gf["f8b"], gf["f8c"],
                     gf["f8d"], gf["a0"], gf["gate"]))
            if gf["missing"]:
                print("       缺字节（SDM10 file 基准，h1v3 期望）：")
                for m in gf["missing"]:
                    print("         %-14s file %s  %#04x → %#04x" % (m["field"], m["file"],
                                                                     m["cur"], m["want"]))
        print("  HAS_G2_SAMPLES=%s  N_SAMPLES=%d" % (j["flags"].get("HAS_G2_SAMPLES"),
                                                    j["flags"].get("N_SAMPLES")))
        print("\n=== 说明 ===")
        for x in j["reasons"]:
            print("  ·", x)
        print("\n★ 判定 = %s" % j["level"])
        print("  " + j["conclusion"])
        snap.update(gate=gate, raw=raw.hex(), decoded=dec, judge=j)
    finally:
        try:
            cam.close()
        except Exception:
            pass

    if a.label:
        out = HERE / ("read_v66_%s.json" % a.label)
        out.write_text(json.dumps(snap, ensure_ascii=False, indent=1, default=str))
        print("\n已保存 %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

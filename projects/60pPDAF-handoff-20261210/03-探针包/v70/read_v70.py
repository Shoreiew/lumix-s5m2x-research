#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v70.py -- v7.0「stock 30p 正对照 + h1v3 60p」只读对照探针 读洞与判读

读洞 PA 0x4_1A000000 + 0x2000..0x2320（写面实测 0x2000..0x2310），每个计数都带 LR/ctx 身份标签：
  H1 StatPas 入口（magic 0xE1E1）：count / ctx 不同值 / LR 不同值 /
     u32[ctx+8] 值分布 / u32[ctx+0xAEAC] 值分布 / u32[ctx+0x318] 值分布 / 事件 A6658 分布
  H2 fill thunk（magic 0xE2E2）：count / LR 分布（视频 0x89E930 vs 静照 0x8B4984）/
     LR 直方图（bin=(LR>>4)&0xF）
  H3 G2 入口（magic 0xE3E3）：count / LR 分布（视频 0x89C43C[callsite 0x89C438] vs
     其它 0x8ABECC[callsite 0x8ABEC8]）/ x0/x1 分布 / ctx pas 标志分布（u8[ctx+0x3C]）

判读码（互斥；由**两份 read 结果对比**才下最终结论，见 --compare）：
  CONTROL_CHAIN_ALIVE : H1/H2/H3 计数>0 且 H1 采到 u32[ctx+8] 出现非 0（30p 正对照期望）
  TARGET_CE_ONLY      : H1/H2/H3 计数>0（CE/上游链活着）但 u32[ctx+8] 全 0（PD 数据面不产数 ⇒ B4）
  TARGET_DEAD         : H1/H2/H3 计数全 0（60p 视频路径根本没走到任一站点）
  辅助：PROBE_BLIND（magic 全缺/不一致 ⇒ hook 未装或洞未写，本份不得判读）、
        TARGET_PARTIAL（部分站点>0 但链不完整 ⇒ 按 540 §五 判据 3/4 分流）、
        TARGET_CE_AND_PD_ALIVE（60p 也出现 ctx+8 非 0 ⇒ 与前提矛盾，需复核 LR/模式）

⚠ 判读前提：stage_v70 ARM + DONE=0x5A5AA5A5；hook/cave live 门禁由 read 脚本回读复核；
⚠ 洞只读；本脚本零写入。
⚠ **必须 30p 与 60p 各一份**：单份 60p 不得下结论（540 §五.2 判据 1 要求正对照先活）。

用法：
  .venv-mac/bin/python work/s9port/probe/v70/read_v70.py --self-test   # 离线自测（不连相机）
  .venv-mac/bin/python work/s9port/probe/v70/read_v70.py --label stock30   # 30p 正对照
  .venv-mac/bin/python work/s9port/probe/v70/read_v70.py --label target60  # h1v3 60p
  .venv-mac/bin/python work/s9port/probe/v70/read_v70.py --compare \
      work/s9port/probe/v70/read_v70_stock30.json work/s9port/probe/v70/read_v70_target60.json
"""
import argparse
import json
import struct
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "work" / "ctl"))
sys.path.insert(0, str(ROOT / "work" / "el3warm"))

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v70.json").read_text())
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE_PA = int(META["hole"]["pa"], 16)
CAVE_PA = int(META["caves"]["merged"]["pa"], 16)
CAVE_LEN = int(META["caves"]["merged"]["len"])
CAVE = (HERE / "cave_merged.bin").read_bytes()
assert len(CAVE) == CAVE_LEN
H1_PA = int(META["hooks"]["statpas"]["site_pa"], 16)
H2_PA = int(META["hooks"]["fill_thunk"]["site_pa"], 16)
H3_PA = int(META["hooks"]["g2_entry"]["site_pa"], 16)
H1_STOCK = bytes.fromhex(META["hooks"]["statpas"]["orig_le"])
H1_NEW = bytes.fromhex(META["hooks"]["statpas"]["new_le"])
H2_STOCK = bytes.fromhex(META["hooks"]["fill_thunk"]["orig_le"])
H2_NEW = bytes.fromhex(META["hooks"]["fill_thunk"]["new_le"])
H3_STOCK = bytes.fromhex(META["hooks"]["g2_entry"]["orig_le"])
H3_NEW = bytes.fromhex(META["hooks"]["g2_entry"]["new_le"])

H1D = dict(magic=0x2000, count=0x2004, idx=0x2008, slot0=0x2010, slot_size=0x20)
H2D = dict(magic=0x2120, count=0x2124, idx=0x2128, ring=0x2130, hist=0x2170)
H3D = dict(magic=0x2200, count=0x2204, idx=0x2208, slot0=0x2210, slot_size=0x20)
BEGIN, END = 0x2000, 0x2320
MAGIC_H1, MAGIC_H2, MAGIC_H3 = 0xE1E1, 0xE2E2, 0xE3E3
IDX_MASK = 7

# LR 身份（file 偏移 = VA − APP_VA；LR = call-site + 4）
LR_H1_CALLERS = {0xDD0110: "A(0xDD010C)", 0xDDF8F4: "B(0xDDF8F0)"}
LR_H2_VIDEO = 0x89E930       # call-site 0x89E92C（视频 capture monitor）
LR_H2_STILL = 0x8B4984       # call-site 0x8B4980（静照）
LR_H3_VIDEO = 0x89C43C       # call-site 0x89C438（视频 monitor）
LR_H3_OTHER = 0x8ABECC       # call-site 0x8ABEC8（另一函数）


# ================================================================ 解码
def _g4(raw, off):
    return struct.unpack_from("<I", raw, off - BEGIN)[0]


def _g8(raw, off):
    return struct.unpack_from("<Q", raw, off - BEGIN)[0]


def used_slots(count):
    if count <= 0:
        return []
    if count >= 8:
        return list(range(8))
    return sorted({k & IDX_MASK for k in range(1, count + 1)})


def lr_file(lr_va):
    """LR(VA) → file 偏移；非 app 段返回 None。"""
    if lr_va is None:
        return None
    f = lr_va - APP_VA
    return f if 0 <= f < 0x10000000 else None


def lr_label_h1(lr_va):
    f = lr_file(lr_va)
    if f is None:
        return "非app段"
    if f in LR_H1_CALLERS:
        return "caller" + LR_H1_CALLERS[f]
    return "other(%#x)" % f


def lr_label_h2(lr_va):
    f = lr_file(lr_va)
    if f is None:
        return "非app段"
    if f == LR_H2_VIDEO:
        return "视频(0x89E930)"
    if f == LR_H2_STILL:
        return "静照(0x8B4984)"
    return "其它(%#x)" % f


def lr_label_h3(lr_va):
    f = lr_file(lr_va)
    if f is None:
        return "非app段"
    if f == LR_H3_VIDEO:
        return "视频(0x89C43C)"
    if f == LR_H3_OTHER:
        return "其它(0x8ABECC)"
    return "未分类(%#x)" % f


def decode(raw):
    assert len(raw) == END - BEGIN, (len(raw), END - BEGIN)
    d = dict(
        h1=dict(magic=_g4(raw, H1D["magic"]), count=_g4(raw, H1D["count"]),
                idx=_g4(raw, H1D["idx"]), used=[], slots=[]),
        h2=dict(magic=_g4(raw, H2D["magic"]), count=_g4(raw, H2D["count"]),
                idx=_g4(raw, H2D["idx"]), used=[], ring=[], hist=[]),
        h3=dict(magic=_g4(raw, H3D["magic"]), count=_g4(raw, H3D["count"]),
                idx=_g4(raw, H3D["idx"]), used=[], slots=[]),
    )
    for k, z in (("h1", H1D), ("h2", H2D), ("h3", H3D)):
        d[k]["used"] = used_slots(d[k]["count"])
    for s in d["h1"]["used"]:
        base = H1D["slot0"] + SZ_H1 * s
        d["h1"]["slots"].append(dict(
            slot=s, x0=_g8(raw, base), lr=_g8(raw, base + 8),
            ctx8=_g4(raw, base + 0x10), aeac=_g4(raw, base + 0x14),
            c318=_g4(raw, base + 0x18), event=_g4(raw, base + 0x1C)))
    for s in range(8):
        d["h2"]["ring"].append(_g8(raw, H2D["ring"] + 8 * s))
    for b in range(16):
        d["h2"]["hist"].append(_g4(raw, H2D["hist"] + 4 * b))
    for s in d["h3"]["used"]:
        base = H3D["slot0"] + SZ_H3 * s
        d["h3"]["slots"].append(dict(
            slot=s, lr=_g8(raw, base), x0=_g8(raw, base + 8),
            x1=_g8(raw, base + 0x10), flag=_g4(raw, base + 0x18)))
    return d


SZ_H1 = 0x20
SZ_H3 = 0x20


# ================================================================ 判读
def distributions(d):
    h1 = dict(
        count=d["h1"]["count"], idx=d["h1"]["idx"],
        ctx=Counter(s["x0"] for s in d["h1"]["slots"]),
        lr=Counter((s["lr"], lr_label_h1(s["lr"])) for s in d["h1"]["slots"]),
        ctx8=Counter(s["ctx8"] for s in d["h1"]["slots"]),
        aeac=Counter(s["aeac"] for s in d["h1"]["slots"]),
        c318=Counter(s["c318"] for s in d["h1"]["slots"]),
        event=Counter(s["event"] for s in d["h1"]["slots"]),
    )
    h2 = dict(
        count=d["h2"]["count"], idx=d["h2"]["idx"],
        lr=Counter((lr, lr_label_h2(lr)) for lr in d["h2"]["ring"] if lr),
        hist={b: v for b, v in enumerate(d["h2"]["hist"]) if v},
    )
    h3 = dict(
        count=d["h3"]["count"], idx=d["h3"]["idx"],
        lr=Counter((s["lr"], lr_label_h3(s["lr"])) for s in d["h3"]["slots"]),
        x0=Counter(s["x0"] for s in d["h3"]["slots"]),
        x1=Counter(s["x1"] for s in d["h3"]["slots"]),
        flag=Counter(s["flag"] for s in d["h3"]["slots"]),
        flag_u8=Counter((s["flag"] & 0xFF) for s in d["h3"]["slots"]),
    )
    return dict(h1=h1, h2=h2, h3=h3)


def judge(d, gate=None):
    """由洞数据本身给出 3 个互斥判读码之一（+ 辅助态）。"""
    gate = gate or {}
    h1, h2, h3 = d["h1"], d["h2"], d["h3"]
    ok1 = h1["magic"] == MAGIC_H1 and h1["count"] > 0
    ok2 = h2["magic"] == MAGIC_H2 and h2["count"] > 0
    ok3 = h3["magic"] == MAGIC_H3 and h3["count"] > 0
    magic_bad = ((h1["count"] > 0 and h1["magic"] != MAGIC_H1)
                 or (h2["count"] > 0 and h2["magic"] != MAGIC_H2)
                 or (h3["count"] > 0 and h3["magic"] != MAGIC_H3))
    gate_bad = bool(gate) and not all(gate.values())
    ctx8 = [s["ctx8"] for s in h1["slots"]]
    ctx8_nonzero = any(v != 0 for v in ctx8)
    aeac = [s["aeac"] for s in h1["slots"]]
    aeac_nonzero = any(v != 0 for v in aeac)
    ev = [s["event"] for s in h1["slots"]]
    ev_nonzero = any(v != 0 for v in ev)
    reasons, inconsistent = [], False
    if h1["count"] == 0 and h2["count"] > 0:
        inconsistent = True
        reasons.append("异常：H2>0 但 H1=0（StatPas 未被调却进了 fill thunk？站点/洞被覆盖？）")
    if gate:
        bad = [k for k, v in gate.items() if v is False]
        if bad:
            reasons.append("live 门禁 FAIL：%s（结论要打折）" % ", ".join(bad))
    if magic_bad or gate_bad:
        verdict = "PROBE_BLIND"
        label = "探针失明：magic 与 count 不一致（hook 未装/洞未写/hook 被覆盖）⇒ 本份不得判读"
        reasons.append("magic: H1=%#x H2=%#x H3=%#x（期望 %#x/%#x/%#x）；"
                       "live 门禁=%s" % (h1["magic"], h2["magic"], h3["magic"],
                                        MAGIC_H1, MAGIC_H2, MAGIC_H3, gate))
        reasons.append("⚠ 未做 live 门禁时，全零洞无法区分「hook 未装」与「未执行」；"
                       "本份判读前必须确认门禁")
    elif ok1 and ok2 and ok3 and ctx8_nonzero:
        verdict = "CONTROL_CHAIN_ALIVE"
        label = ("H1/H2/H3 三站点同轮全活，且 u32[ctx+8] 出现非 0 ⇒ PD 数据面在产数"
                 "（30p 正对照期望；若这是 60p 则与前提矛盾，需复核）")
        reasons.append("H1=%d / H2=%d / H3=%d；ctx+8 分布=%s"
                       % (h1["count"], h2["count"], h3["count"],
                          {hex(k): v for k, v in Counter(ctx8).items()}))
    elif ok1 and ok2 and ok3:
        verdict = "TARGET_CE_ONLY"
        label = ("H1/H2/H3 三站点同轮全活，但 u32[ctx+8] 全 0 ⇒ 上游/CE 链活着、"
                 "PD 数据面不产数（540 §五 判据 2 = B4 定案候选）")
        reasons.append("H1=%d / H2=%d / H3=%d；ctx+8 全 0；ctx+0xAEAC 分布=%s；事件=%s"
                       % (h1["count"], h2["count"], h3["count"],
                          {hex(k): v for k, v in Counter(aeac).items()},
                          {hex(k): v for k, v in Counter(ev).items()}))
    elif not (ok1 or ok2 or ok3):
        verdict = "TARGET_DEAD"
        label = "H1/H2/H3 三站点计数全 0 ⇒ 触发期间视频路径没走到任一站点（请求/描述符层）"
        reasons.append("三 count=0（magic 对但未执行）")
    else:
        verdict = "TARGET_PARTIAL"
        label = ("部分站点有计数但链不完整（H1=%d/H2=%d/H3=%d）⇒ 按 540 §五 判据 3/4 分流"
                 % (h1["count"], h2["count"], h3["count"]))
        reasons.append("活：%s" % ", ".join(
            k for k, v in (("H1", ok1), ("H2", ok2), ("H3", ok3)) if v))
    # LR/ctx 身份提示（540 §六.3：所有计数必须带路径身份）
    lrs_h1 = sorted({s["lr"] for s in h1["slots"]})
    if lrs_h1:
        known = [lr_label_h1(v) for v in lrs_h1]
        reasons.append("H1 LR 身份：%s" % ", ".join(known))
    lrs_h2 = Counter(lr_label_h2(lr) for lr in h2["ring"] if lr)
    if lrs_h2:
        reasons.append("H2 LR 分布：%s" % dict(lrs_h2))
    lrs_h3 = Counter(lr_label_h3(s["lr"]) for s in h3["slots"])
    if lrs_h3:
        reasons.append("H3 LR 分布：%s" % dict(lrs_h3))
    flags = [s["flag"] & 0xFF for s in h3["slots"]]
    if flags:
        reasons.append("H3 ctx 标志 u8[ctx+0x3C] 分布：%s"
                       % {hex(k): v for k, v in Counter(flags).items()})
    if not ctx8_nonzero:
        reasons.append("ctx+8 全 0（PD 帧号未动）")
    if not ev_nonzero:
        reasons.append("事件 A6658 采样全 0（bit0/bit1 均未置）")
    return dict(verdict=verdict, label=label, statpas_called=ok1, fill_ran=ok2,
                g2_ran=ok3, ctx8_nonzero=ctx8_nonzero, aeac_nonzero=aeac_nonzero,
                event_nonzero=ev_nonzero, inconsistent=inconsistent,
                h1_count=h1["count"], h2_count=h2["count"], h3_count=h3["count"],
                reasons=reasons)


# ================================================================ 对比两份 read（30p vs 60p）
def _snap_counts(snap):
    """从已落盘 json 的 decode 段重算双模式对比指标（不依赖 distributions 序列化形式）。"""
    d = snap["decode"]
    h1, h2, h3 = d["h1"], d["h2"], d["h3"]
    s1 = h1.get("slots", [])
    s3 = h3.get("slots", [])
    ring = h2.get("ring", [])
    return dict(
        h1_count=h1.get("count", 0), h2_count=h2.get("count", 0),
        h3_count=h3.get("count", 0),
        ctx8_nz=sum(1 for x in s1 if x.get("ctx8", 0) != 0),
        aeac_nz=sum(1 for x in s1 if x.get("aeac", 0) != 0),
        event_nz=sum(1 for x in s1 if x.get("event", 0) != 0),
        h2_video=sum(1 for lr in ring if lr and lr_label_h2(lr).startswith("视频")),
        h2_still=sum(1 for lr in ring if lr and lr_label_h2(lr).startswith("静照")),
        h3_video=sum(1 for x in s3 if x.get("lr") and lr_label_h3(x["lr"]).startswith("视频")),
        h3_other=sum(1 for x in s3 if x.get("lr") and
                     lr_label_h3(x["lr"]).startswith("其它")),
        n1=len(s1), n2=len([lr for lr in ring if lr]), n3=len(s3),
    )


def compare(ja, jb, name_a="30p", name_b="60p"):
    """两份已落盘 read json → 双模式最终判据（540 §五.2 判据 1/2/3）。"""
    va = ja["judge"]["verdict"]
    vb = jb["judge"]["verdict"]
    ca, cb = _snap_counts(ja), _snap_counts(jb)
    out = dict(name_a=name_a, name_b=name_b, verdict_a=va, verdict_b=vb, table=[],
               counts_a=ca, counts_b=cb, conclusion="", stop_condition="")
    rows = [("H1 StatPas count", "h1_count"), ("H2 fill thunk count", "h2_count"),
            ("H3 G2 count", "h3_count"), ("H1 ctx+8 非0槽数", "ctx8_nz"),
            ("H1 ctx+0xAEAC 非0槽数", "aeac_nz"), ("H1 事件 A6658 非0槽数", "event_nz"),
            ("H2 视频LR槽数", "h2_video"), ("H2 静照LR槽数", "h2_still"),
            ("H3 视频LR槽数", "h3_video"), ("H3 其它LR槽数", "h3_other")]
    out["table"] = [dict(item=k, a=ca[f], b=cb[f]) for k, f in rows]
    if va == "CONTROL_CHAIN_ALIVE" and vb == "TARGET_CE_ONLY":
        out["conclusion"] = ("正对照活 + 60p 仅 CE 链活而 ctx+8 不动 ⇒ **B4 定案**"
                             "（CE/StatPas 已配置但 PD 数据面不产数；下一步查 "
                             "senStripNum/area 与 address_lsi 写者，540 §四.2/§五 判据 2）")
        out["code"] = "B4_CE_WRITES_NO_PD_DATA"
    elif va == "CONTROL_CHAIN_ALIVE" and vb == "TARGET_DEAD":
        out["conclusion"] = ("正对照活 + 60p 三站点全 0 ⇒ 60p 视频路径没走到 StatPas/fill/G2，"
                             "回请求/描述符层（备选路线 A，540 §五 判据 3）")
        out["code"] = "TARGET_UPSTREAM_DEAD"
    elif va != "CONTROL_CHAIN_ALIVE":
        out["conclusion"] = ("**正对照未活 ⇒ 观测链本身不可信**（探针失明/未装/模式没触发/洞被覆盖）；"
                             "本轮 60p 结果作废，不得据此开下一层（540 §五 停止条件①）")
        out["code"] = "PROBE_BLIND_CONTROL_BROKEN"
    elif vb == "CONTROL_CHAIN_ALIVE":
        out["conclusion"] = ("60p 也出现 ctx+8 非 0 ⇒ 与「60p 无 PDAF」前提矛盾："
                             "先复核 LR 身份（H2/H3 视频 vs 静照比例）、录制模式与 h1v3 是否生效")
        out["code"] = "TARGET_CE_AND_PD_ALIVE_REVIEW"
    else:
        out["conclusion"] = ("两份结果均不满足 540 §五.2 判据 1/2；按 TARGET_PARTIAL 分流并检查站点时序")
        out["code"] = "INCONCLUSIVE"
    out["stop_condition"] = ("①本实验未拿到 raw + live 门禁全过 ⇒ 本轮作废；"
                             "②连续 2 轮同一判据无新字节 ⇒ 停该路线；"
                             "③向上游回退 >1 层 ⇒ 复盘（540 §五.2）")
    return out


# ================================================================ 序列化
def _jsonable(o):
    if isinstance(o, Counter) or isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(x) for x in o]
    return o


# ================================================================ 自测
def _mk_raw(h1_count=4, h2_count=3, h3_count=2, ctx=(0x1_17CDA6F8,),
            ctx8=(0,), aeac=(0xFFFF0000,), c318=(3,), event=(0,),
            lr2=(0x1_1D2D4930,), lr3=(0x1_1D2D243C,)):
    raw = bytearray(END - BEGIN)

    def p32(off, v):
        struct.pack_into("<I", raw, off - BEGIN, v & 0xFFFFFFFF)

    def p64(off, v):
        struct.pack_into("<Q", raw, off - BEGIN, v & 0xFFFFFFFFFFFFFFFF)
    p32(H1D["magic"], MAGIC_H1)
    p32(H1D["count"], h1_count)
    p32(H1D["idx"], h1_count & 7)
    p32(H2D["magic"], MAGIC_H2)
    p32(H2D["count"], h2_count)
    p32(H2D["idx"], h2_count & 7)
    p32(H3D["magic"], MAGIC_H3)
    p32(H3D["count"], h3_count)
    p32(H3D["idx"], h3_count & 7)
    for k in range(1, h1_count + 1):
        s = k & 7
        base = H1D["slot0"] + SZ_H1 * s
        p64(base, ctx[k % len(ctx)])
        p64(base + 8, APP_VA + 0xDD0110)
        p32(base + 0x10, ctx8[k % len(ctx8)])
        p32(base + 0x14, aeac[k % len(aeac)])
        p32(base + 0x18, c318[k % len(c318)])
        p32(base + 0x1C, event[k % len(event)])
    for k in range(1, h2_count + 1):
        p64(H2D["ring"] + 8 * (k & 7), lr2[k % len(lr2)])
        f = lr2[k % len(lr2)] - APP_VA
        p32(H2D["hist"] + 4 * ((f >> 4) & 0xF), 1)
    for k in range(1, h3_count + 1):
        s = k & 7
        base = H3D["slot0"] + SZ_H3 * s
        p64(base, lr3[k % len(lr3)])
        p64(base + 8, 0x1_16EA62D8)
        p64(base + 0x10, ctx[k % len(ctx)])
        p32(base + 0x18, 0x00000001)
    return bytes(raw)


def snapshot(label, gate, raw, j=None):
    d = decode(raw)
    dist = distributions(d)
    j = j or judge(d, gate)
    return dict(label=label, gate=gate, decode=_jsonable(d),
                distributions=_jsonable(dist), judge=_jsonable(j)), d, dist, j


def self_test():
    print("=== read_v70 self-test（离线，不连相机）===")
    ok = fail = 0

    def ck(name, cond):
        nonlocal ok, fail
        print(("  [PASS] " if cond else "  [FAIL] ") + name)
        ok += 1 if cond else 0
        fail += 0 if cond else 1

    # 1) 30p 正对照：ctx8 非 0
    d = decode(_mk_raw(ctx8=(0x11,)))
    j = judge(d)
    ck("1 30p 场景（计数>0 + ctx+8 非0）⇒ CONTROL_CHAIN_ALIVE",
       j["verdict"] == "CONTROL_CHAIN_ALIVE" and j["ctx8_nonzero"])
    # 2) 60p CE_ONLY：ctx8 全 0
    d = decode(_mk_raw())
    j = judge(d)
    ck("2 60p 场景（计数>0 + ctx+8 全0）⇒ TARGET_CE_ONLY", j["verdict"] == "TARGET_CE_ONLY")
    # 3) 死链
    d = decode(_mk_raw(h1_count=0, h2_count=0, h3_count=0))
    j = judge(d)
    ck("3 三站点 0 ⇒ TARGET_DEAD", j["verdict"] == "TARGET_DEAD")
    # 4) 部分活
    d = decode(_mk_raw(h1_count=5, h2_count=0, h3_count=0, ctx8=(0,)))
    j = judge(d)
    ck("4 只有 H1 ⇒ TARGET_PARTIAL", j["verdict"] == "TARGET_PARTIAL")
    # 5) 探针失明
    raw = bytearray(_mk_raw())
    struct.pack_into("<I", raw, H1D["magic"] - BEGIN, 0)
    d = decode(bytes(raw))
    j = judge(d)
    ck("5 magic 缺 ⇒ PROBE_BLIND（不得判读）", j["verdict"] == "PROBE_BLIND")
    # 6) LR 身份
    d = decode(_mk_raw())
    dist = distributions(d)
    ck("6 H2 LR 分布含视频类且计数=3",
       sum(v for (lr, lab), v in dist["h2"]["lr"].items() if lab.startswith("视频")) == 3)
    ck("7 H3 LR 分布含视频类",
       any(lab.startswith("视频") for (lr, lab), v in dist["h3"]["lr"].items()))
    ck("8 H1 LR 身份 = callerA(0xDD010C)",
       all(lab == "callerA(0xDD010C)" for (lr, lab) in dist["h1"]["lr"]))
    # 9) ctx+8 / AEAC / 事件分布
    d = decode(_mk_raw(ctx8=(0x11, 0x22), aeac=(0xFFFF0000,), event=(2,)))
    dist = distributions(d)
    ck("9 ctx 不同值 / ctx+8 值分布（2 值）/ AEAC 哨兵 / 事件 bit1",
       len(dist["h1"]["ctx"]) >= 1 and len(dist["h1"]["ctx8"]) == 2
       and 0xFFFF0000 in dist["h1"]["aeac"] and 2 in dist["h1"]["event"])
    # 10) hist 桶
    ck("10 H2 hist bin3 = 1（视频 LR (>>4)&0xF=3）", dist["h2"]["hist"].get(3) == 1)
    # 11) 对比：30p 活 + 60p CE_ONLY ⇒ B4
    ja, _, _, _ = snapshot("stock30", {"cave": True}, _mk_raw(ctx8=(0x11,)))
    jb, _, _, _ = snapshot("target60", {"cave": True}, _mk_raw())
    cmp_ = compare(ja, jb)
    ck("11 compare：正对照活 + 60p CE_ONLY ⇒ B4_CE_WRITES_NO_PD_DATA",
       cmp_["code"] == "B4_CE_WRITES_NO_PD_DATA")
    # 12) 对比：正对照死 ⇒ 作废
    ja2, _, _, _ = snapshot("stock30_dead", {"cave": True},
                            _mk_raw(h1_count=0, h2_count=0, h3_count=0, ctx8=(0,)))
    cmp2 = compare(ja2, jb)
    ck("12 compare：正对照死 ⇒ PROBE_BLIND_CONTROL_BROKEN（本轮作废）",
       cmp2["code"] == "PROBE_BLIND_CONTROL_BROKEN")
    # 13) 对比：60p 死 ⇒ 上游
    jb2, _, _, _ = snapshot("target60_dead", {"cave": True},
                            _mk_raw(h1_count=0, h2_count=0, h3_count=0, ctx8=(0,)))
    cmp3 = compare(ja, jb2)
    ck("13 compare：正对照活 + 60p 死 ⇒ TARGET_UPSTREAM_DEAD", cmp3["code"] == "TARGET_UPSTREAM_DEAD")
    # 14) json 判读码齐全
    txt = json.dumps(META["judge"])
    ck("14 json 判读码齐全（CONTROL_CHAIN_ALIVE / TARGET_CE_ONLY / TARGET_DEAD / 对比说明）",
       all(k in txt for k in ("CONTROL_CHAIN_ALIVE", "TARGET_CE_ONLY", "TARGET_DEAD",
                              "--compare")))
    # 15) 读窗 / 洞布局
    ck("15 读窗 = 0x2000..0x2320（0x320B），H1/H2/H3 区不重叠",
       META["hole"]["read_range"] == [0x2000, 0x2320] and END - BEGIN == 0x320
       and H1D["slot0"] + 8 * SZ_H1 <= H2D["magic"]
       and H2D["hist"] + 64 <= H3D["magic"]
       and H3D["slot0"] + 8 * SZ_H3 <= 0x2310)
    # 16) used_slots
    ck("16 used_slots 0/1/7/8/9", used_slots(0) == [] and used_slots(1) == [1]
       and used_slots(7) == [1, 2, 3, 4, 5, 6, 7] and used_slots(8) == list(range(8))
       and used_slots(9) == list(range(8)))
    print("\n=== self-test：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


# ================================================================ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="", help="把结果另存 read_v70_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    ap.add_argument("--compare", nargs=2, metavar=("A_JSON", "B_JSON"),
                    help="对比两份 read json（A=30p 正对照，B=60p 目标）")
    ap.add_argument("--no-live", action="store_true", help="跳过 cave/hook live 门禁回读")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.compare:
        ja = json.loads(Path(a.compare[0]).read_text())
        jb = json.loads(Path(a.compare[1]).read_text())
        r = compare(ja, jb, ja.get("label") or "A(30p)", jb.get("label") or "B(60p)")
        print("=== 双模式对比（A=%s / B=%s）===" % (r["name_a"], r["name_b"]))
        print("  A verdict = %s\n  B verdict = %s" % (r["verdict_a"], r["verdict_b"]))
        print("  %-24s %-10s %-10s" % ("指标", "A", "B"))
        for row in r["table"]:
            print("  %-24s %-10s %-10s" % (row["item"], row["a"], row["b"]))
        print("\n=== 结论（code=%s）===" % r["code"])
        print("  %s" % r["conclusion"])
        print("  停止条件：%s" % r["stop_condition"])
        return 0

    import el3warm  # 延迟导入：--self-test/--compare 不碰 USB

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
        print("=== live 门禁（v7.0：cave_merged + 3 hook）===")
        gate = {}
        if not a.no_live:
            lv = rd(cam, CAVE_PA, CAVE_LEN, "cave")
            gate["cave"] = lv == CAVE
            print("  cave_merged %#011x len %d: %s"
                  % (CAVE_PA, CAVE_LEN,
                     "OK(本包)" if gate["cave"] else
                     ("stock 全零（未装）" if not any(lv) else "!! 非本包（未装/被覆盖）")))
            for name, pa, new, stock, site in (
                    ("hook_statpas", H1_PA, H1_NEW, H1_STOCK, "0xCEEE80"),
                    ("hook_fill_thunk", H2_PA, H2_NEW, H2_STOCK, "0x8CB1B0"),
                    ("hook_g2_entry", H3_PA, H3_NEW, H3_STOCK, "0x89B050")):
                h = rd(cam, pa, 4, name)
                gate[name] = h == new
                print("  %-16s %#011x file %s: %s %s"
                      % (name, pa, site, h.hex(),
                         "OK(b→cave)" if gate[name] else
                         ("stock（未装）" if h == stock else "!! 未知")))
        raw = rd(cam, HOLE_PA + BEGIN, END - BEGIN, "hole")
        if a.raw:
            print("\nraw hole %#x + %#x..%#x: %s" % (HOLE_PA, BEGIN, END, raw.hex()))
        d = decode(raw)
        dist = distributions(d)
        j = judge(d, gate)
        print("\n=== H1 StatPas 入口（file 0xCEEE80 / magic 0xE1E1）===")
        print("  count=%d idx=%d 覆盖槽=%s" % (d["h1"]["count"], d["h1"]["idx"],
                                              d["h1"]["used"]))
        print("  ctx 不同值（%d 个）: %s"
              % (len(dist["h1"]["ctx"]), [hex(v) for v in dist["h1"]["ctx"]]))
        print("  LR 不同值: %s" % [(hex(lr), lab, n) for (lr, lab), n in
                                   dist["h1"]["lr"].items()])
        print("  ctx+8  值分布: %s" % {hex(k): v for k, v in dist["h1"]["ctx8"].items()})
        print("  ctx+0xAEAC 值分布: %s" % {hex(k): v for k, v in dist["h1"]["aeac"].items()})
        print("  ctx+0x318 值分布: %s" % {hex(k): v for k, v in dist["h1"]["c318"].items()})
        print("  事件 A6658 值分布: %s" % {hex(k): v for k, v in dist["h1"]["event"].items()})
        print("\n=== H2 fill thunk（file 0x8CB1B0 / magic 0xE2E2）===")
        print("  count=%d idx=%d" % (d["h2"]["count"], d["h2"]["idx"]))
        print("  LR 分布（期望视频 0x89E930 / 静照 0x8B4984 两类）: %s"
              % [(lab, n) for (lr, lab), n in dist["h2"]["lr"].items()])
        print("  LR 直方图（bin=(LR>>4)&0xF）非零桶: %s"
              % {k: v for k, v in dist["h2"]["hist"].items()})
        print("\n=== H3 G2 入口（file 0x89B050 / magic 0xE3E3）===")
        print("  count=%d idx=%d" % (d["h3"]["count"], d["h3"]["idx"]))
        print("  LR 分布（期望视频 0x89C43C[callsite 0x89C438] / 其它 0x8ABECC[callsite 0x8ABEC8]）: %s"
              % [(lab, n) for (lr, lab), n in dist["h3"]["lr"].items()])
        print("  ctx pas 标志 u8[ctx+0x3C] 分布: %s"
              % {hex(k): v for k, v in dist["h3"]["flag_u8"].items()})
        print("  4B 打包标志分布: %s" % {hex(k): v for k, v in dist["h3"]["flag"].items()})
        print("\n=== 判读（单份；最终必须 --compare 两份） ===")
        print("  verdict = %s" % j["verdict"])
        print("  %s" % j["label"])
        for r in j["reasons"]:
            print("  · %s" % r)
        snap = dict(label=a.label, gate=gate, decode=_jsonable(d),
                    distributions=_jsonable(dist), judge=_jsonable(j))
        out = HERE / ("read_v70%s.json" % ("_" + a.label if a.label else ""))
        out.write_text(json.dumps(snap, ensure_ascii=False, indent=1))
        print("\n  结果已存 %s" % out)
        print("  下一步：30p 与 60p 各跑一���后执行")
        print("    read_v70.py --compare read_v70_stock30.json read_v70_target60.json")
        return 0
    finally:
        try:
            cam.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

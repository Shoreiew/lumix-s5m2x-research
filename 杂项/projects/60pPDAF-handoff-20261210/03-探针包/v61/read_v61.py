#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v61.py -- v6.1「6 站点组合探针」读洞与判读

读洞 PA 0x4_1A000000 + 0x1000..0x1700（6 个洞区），判读：
  STATPAS_CALLED        : H1 magic=0xD1D1 且 count>0（StatPas 被调用）
  CE_RAN                : H2 magic=0xD2D2 且 count>0（per-strip CE 配置写块执行）
  EVENT_SETTER_CALLED   : H3 magic=0xD3D3 且 count>0（PAS 事件状态 setter 被调用）
  PUBLISH_RAN           : H5 magic=0xD5D5 且 count>0（PD 环 valid 唯一置 1 者被调用）
  PASTOP_DOWNLOAD_RAN   : H7 magic=0xD7D7 且 count>0（CE_STAT_PAS_TOP_Ctrl 下装执行）
  END_GATE              : H6 magic=0xD6D6 且 count>0；并给 8 组 record 字段 dump：
                          u32[record+0x1C68] / [+0x1C6C]（NULL 门）/ [+0xC98]/[+0xCA4]（output_enable）

⚠ 判读前提：stage_v61 ARM + DONE=0x5A5AA5A5；8 个 desc 均为本包（脚本做 live 门禁）。
⚠ 洞只读；本脚本零写入。

用法：
  .venv-mac/bin/python work/s9port/probe/v61/read_v61.py --self-test   # 离线自测（不连相机）
  .venv-mac/bin/python work/s9port/probe/v61/read_v61.py               # 服务模式读洞
  .venv-mac/bin/python work/s9port/probe/v61/read_v61.py --raw --label 60pE2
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
META = json.loads((HERE / "build_v61.json").read_text())

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE_PA = int(META["hole"]["pa"], 16)
V60_PA = int(META["caves"]["v60"]["pa"], 16)
V60_LEN = int(META["caves"]["v60"]["len"])
NEW_PA = int(META["caves"]["new"]["pa"], 16)
NEW_LEN = int(META["caves"]["new"]["len"])
C_V60 = (HERE / "cave_v60.bin").read_bytes()
C_NEW = (HERE / "cave_new.bin").read_bytes()
assert len(C_V60) == V60_LEN and len(C_NEW) == NEW_LEN

TAGS = ("H1", "H2", "H3", "H5", "H6", "H7")
HOOKS = {t: META["hooks"][t] for t in TAGS}
MAGIC = {t: int(HOOKS[t]["magic"], 16) for t in TAGS}
SITE_PA = {t: int(HOOKS[t]["site_pa"], 16) for t in TAGS}
STOCK = {t: bytes.fromhex(HOOKS[t]["orig_le"]) for t in TAGS}
NEWB = {t: bytes.fromhex(HOOKS[t]["new_le"]) for t in TAGS}
BEGIN, END = META["hole"]["read_range"]

D = dict(
    H1=dict(magic=0x1000, count=0x1004, idx=0x1008, x0=0x1040, x1=0x1080, x30=0x10C0),
    H2=dict(magic=0x1100, count=0x1104, idx=0x1108, x30=0x1140, x8=0x1180, x20=0x11C0),
    H3=dict(magic=0x1200, count=0x1204, idx=0x1208, x0=0x1240, x1=0x1280,
            x2=0x12C0, x3=0x1300, x30=0x1340),
    H5=dict(magic=0x1400, count=0x1404, idx=0x1408, x30=0x1440, x0=0x1480),
    H6=dict(magic=0x1500, count=0x1504, idx=0x1508, x24=0x1510,
            f1c68=0x1550, f1c6c=0x1570, fc98=0x1590, fca4=0x15B0),
    H7=dict(magic=0x1600, count=0x1604, idx=0x1608, x30=0x1640, x1=0x1680,
            pd_pixel=0x16C0, mode=0x16C4, pgain=0x16C8, int_cand=0x16CC, plus10=0x16D0),
)
# 与 json hole.layout 交叉核对（防布局漂移）
_LAYOUT = {(int(x["off"], 16), x["field"]) for x in META["hole"]["layout"]}
assert len(_LAYOUT) == sum(len(v) for v in D.values())
IDX_MASK = 7
LR_EXPECT = 0x1_1DD0110          # 0xDD010C bl Isp_common_StatPas 的返回地址
H5_TARGET = int(META["pcrel_basis"]["H5"]["decoded_target"], 16)


# ================================================================ 解码
def _g4(raw, off):
    return struct.unpack_from("<I", raw, off - BEGIN)[0]


def _g8(raw, off):
    return struct.unpack_from("<Q", raw, off - BEGIN)[0]


def used_slots(count):
    if count <= 0:
        return []
    return sorted({k & IDX_MASK for k in range(1, min(count, 8) + 1)})


def decode(raw):
    assert len(raw) == END - BEGIN, (len(raw), END - BEGIN)
    d = {}
    for t in TAGS:
        x = dict(magic=_g4(raw, D[t]["magic"]), count=_g4(raw, D[t]["count"]),
                 idx=_g4(raw, D[t]["idx"]), used=used_slots(_g4(raw, D[t]["count"])),
                 samples={})
        d[t] = x
    for s in d["H1"]["used"]:
        d["H1"]["samples"][s] = dict(x0=_g8(raw, D["H1"]["x0"] + 8 * s),
                                     x1=_g8(raw, D["H1"]["x1"] + 8 * s),
                                     x30=_g8(raw, D["H1"]["x30"] + 8 * s))
    for s in d["H2"]["used"]:
        d["H2"]["samples"][s] = dict(x30=_g8(raw, D["H2"]["x30"] + 8 * s),
                                     x8=_g8(raw, D["H2"]["x8"] + 8 * s),
                                     x20=_g8(raw, D["H2"]["x20"] + 8 * s))
    for s in d["H3"]["used"]:
        d["H3"]["samples"][s] = {k: _g8(raw, D["H3"][k] + 8 * s)
                                 for k in ("x0", "x1", "x2", "x3", "x30")}
    for s in d["H5"]["used"]:
        d["H5"]["samples"][s] = {k: _g8(raw, D["H5"][k] + 8 * s) for k in ("x30", "x0")}
    # H6：8 组 End 描述符 dump（u32 数组；组号 = 槽号，count 覆盖的槽才有效）
    d["H6"]["groups"] = {}
    for s in d["H6"]["used"]:
        d["H6"]["groups"][s] = dict(
            x24=_g8(raw, D["H6"]["x24"] + 8 * s),
            f1c68=_g4(raw, D["H6"]["f1c68"] + 4 * s),
            f1c6c=_g4(raw, D["H6"]["f1c6c"] + 4 * s),
            fc98=_g4(raw, D["H6"]["fc98"] + 4 * s),
            fca4=_g4(raw, D["H6"]["fca4"] + 4 * s))
    for s in d["H7"]["used"]:
        d["H7"]["samples"][s] = {k: _g8(raw, D["H7"][k] + 8 * s) for k in ("x30", "x1")}
    d["H7"]["pastop"] = {k: _g4(raw, D["H7"][k]) for k in
                         ("pd_pixel", "mode", "pgain", "int_cand", "plus10")}
    return d


# ================================================================ 判读
def judge(d, gate=None):
    gate = gate or {}
    flags = {t: (d[t]["magic"] == MAGIC[t] and d[t]["count"] > 0) for t in TAGS}
    named = dict(STATPAS_CALLED=flags["H1"], CE_RAN=flags["H2"],
                 EVENT_SETTER_CALLED=flags["H3"], PUBLISH_RAN=flags["H5"],
                 PASTOP_DOWNLOAD_RAN=flags["H7"], END_GATE=flags["H6"])
    reasons, inconsistent = [], []
    # End gate 统计
    h6 = d["H6"]
    end_groups = h6["groups"]
    end_pass = [s for s, g in end_groups.items() if g["f1c6c"] != 0]
    end_nonnull = [s for s, g in end_groups.items() if g["f1c68"] != 0]
    end_out_en = [s for s, g in end_groups.items() if (g["fc98"] or g["fca4"])]
    end = dict(ran=flags["H6"], groups=len(end_groups), gate_pass=len(end_pass),
               gate_pass_slots=end_pass, nonnull_desc=len(end_nonnull),
               output_enable=len(end_out_en), slots=end_groups)
    # 一致性
    if named["CE_RAN"] and not named["STATPAS_CALLED"]:
        inconsistent.append("H2 有数据但 H1 无（hook 未装/未生效？）")
    if named["PUBLISH_RAN"] and not named["STATPAS_CALLED"]:
        inconsistent.append("H5(环 valid) 有数据但 StatPas 未被调用（调用链异常）")
    if named["EVENT_SETTER_CALLED"] and not named["CE_RAN"]:
        inconsistent.append("H3(事件 setter) 有数据但 CE 配置写点未执行（跨链异常）")
    if named["PASTOP_DOWNLOAD_RAN"] and not named["CE_RAN"]:
        inconsistent.append("H7(TOP_Ctrl) 有数据但 H2(per-strip CE) 未执行（顺序异常）")
    if gate:
        bad = [k for k, v in gate.items() if v is False]
        if bad:
            reasons.append("live 门禁 FAIL：%s（结论要打折）" % ", ".join(bad))
    # 主判读（沿因果链：StatPas → CE 配置 → TOP ctrl → 事件/发布 → End 门）
    if not named["STATPAS_CALLED"]:
        verdict = "STATPAS_NOT_CALLED"
        label = "StatPas 未被调用（H1 magic/count 无效）⇒ 上游请求/门未到"
    elif not named["CE_RAN"]:
        verdict = "CE_NOT_RUN"
        label = "StatPas 被调用但未走 per-strip CE 配置块（入口 4 使能门/desc busy 等早退）"
    else:
        verdict = "CE_RAN"
        label = "StatPas 被调用且 per-strip CE 配置块执行"
    reasons.append("计数：H1=%d H2=%d H3=%d H5=%d H6=%d H7=%d"
                   % (d["H1"]["count"], d["H2"]["count"], d["H3"]["count"],
                      d["H5"]["count"], d["H6"]["count"], d["H7"]["count"]))
    if end["ran"]:
        reasons.append("End 门：%d 组采样，1C68≠0=%d，1C6C≠0(gate pass)=%d，"
                       "output_enable≠0=%d"
                       % (end["groups"], end["nonnull_desc"], end["gate_pass"],
                          end["output_enable"]))
        if end["gate_pass"] == 0 and end["groups"] > 0:
            reasons.append("★ End 全部 1C6C==0 ⇒ param+0x90=NULL，StatPas 永远拿不到 PAS 描述符"
                           "（跨组件未回填 +0x1C68/+0x1C6C）——这是\"CE 执行但无 PD 数据\"的确定解释之一")
        elif end["nonnull_desc"] == 0 and end["gate_pass"] > 0:
            reasons.append("1C6C≠0 但 1C68==0 ⇒ param+0x90 指向 record+0x1C68 全零（描述符未回填）")
    # 结论句（回答本包问题：CE 执行 456 次后为何事件/环仍空）
    if named["CE_RAN"] and not named["PUBLISH_RAN"] and not named["EVENT_SETTER_CALLED"]:
        reasons.append("★ CE 配置已执行，但 H5(环 valid 唯一置 1) 与 H3(PAS 事件 setter) 都 0 次 ⇒ "
                       "CE 配置并未变成 PAS 事件/PD 环数据；断点在 CE 实际产出/事件投递层，"
                       "不是\"StatPas 没跑\"")
    if named["PASTOP_DOWNLOAD_RAN"] and not named["PUBLISH_RAN"]:
        p = d["H7"]["pastop"]
        reasons.append("★ TOP_Ctrl 已下装（pastop: pd_pixel=%d mode=%d pgain=%d +0xC=%d int_mode=%d）"
                       "但 PD 环 valid 仍未被置 1 ⇒ 断在 CE/PAS DMA 产出→发布链" % (
                           p["pd_pixel"], p["mode"], p["pgain"], p["int_cand"], p["plus10"]))
    if named["EVENT_SETTER_CALLED"] and not named["PUBLISH_RAN"]:
        reasons.append("事件 setter 跑过但发布链未跑 ⇒ 事件→发布之间的映射/帧号匹配未成立")
    # LR/调用者辅助
    lrs = sorted({v["x30"] for v in d["H1"]["samples"].values()})
    if lrs:
        if lrs == [LR_EXPECT]:
            reasons.append("H1 x30(LR) 全 = %#x == 0xDD010C bl 返回地址（提交/分派链）" % LR_EXPECT)
        else:
            reasons.append("H1 x30(LR) = %s（期望 %#x；非该值说明另有调用者）"
                           % ([hex(v) for v in lrs[:4]], LR_EXPECT))
    return dict(verdict=verdict, label=label, flags=flags,
                statpas_called=named["STATPAS_CALLED"], ce_ran=named["CE_RAN"],
                event_setter_called=named["EVENT_SETTER_CALLED"],
                publish_ran=named["PUBLISH_RAN"],
                pastop_download_ran=named["PASTOP_DOWNLOAD_RAN"],
                end_gate=end, inconsistent=inconsistent, reasons=reasons,
                counts={t: d[t]["count"] for t in TAGS})


# ================================================================ 自测
def _mk(counts=None, badmagic=(), rec=None, pastop=(1, 1, 0, 2, 2)):
    counts = counts or {}
    rec = rec or dict(f1c68=0x1_17B760, f1c6c=1, fc98=1, fca4=0)
    raw = bytearray(END - BEGIN)

    def p32(off, v):
        struct.pack_into("<I", raw, off - BEGIN, v & 0xFFFFFFFF)

    def p64(off, v):
        struct.pack_into("<Q", raw, off - BEGIN, v & 0xFFFFFFFFFFFFFFFF)
    for t in TAGS:
        c = counts.get(t, 0)
        p32(D[t]["magic"], 0xDEAD if t in badmagic else MAGIC[t])
        p32(D[t]["count"], c)
        p32(D[t]["idx"], c & IDX_MASK)
    for k in range(1, counts.get("H1", 0) + 1):
        s = k & IDX_MASK
        p64(D["H1"]["x0"] + 8 * s, 0x1_17CDA6F8)
        p64(D["H1"]["x1"] + 8 * s, 0x1_16E5B000)
        p64(D["H1"]["x30"] + 8 * s, LR_EXPECT)
    for k in range(1, counts.get("H2", 0) + 1):
        s = k & IDX_MASK
        p64(D["H2"]["x30"] + 8 * s, 0x1_00CF0354)
        p64(D["H2"]["x8"] + 8 * s, k & 7)
        p64(D["H2"]["x20"] + 8 * s, 0x1_17B74400 + k * 0x100)
    for k in range(1, counts.get("H3", 0) + 1):
        s = k & IDX_MASK
        for j, reg in enumerate(("x0", "x1", "x2", "x3")):
            p64(D["H3"][reg] + 8 * s, 2 + j)
        p64(D["H3"]["x30"] + 8 * s, 0x1_00CF0354)
    for k in range(1, counts.get("H5", 0) + 1):
        s = k & IDX_MASK
        p64(D["H5"]["x30"] + 8 * s, 0x1_00CF0354)
        p64(D["H5"]["x0"] + 8 * s, 0x1_0FDF8998)
    for k in range(1, counts.get("H6", 0) + 1):
        s = k & IDX_MASK
        p64(D["H6"]["x24"] + 8 * s, 0x1_17B74398)
        p32(D["H6"]["f1c68"] + 4 * s, rec["f1c68"])
        p32(D["H6"]["f1c6c"] + 4 * s, rec["f1c6c"])
        p32(D["H6"]["fc98"] + 4 * s, rec["fc98"])
        p32(D["H6"]["fca4"] + 4 * s, rec["fca4"])
    for k in range(1, counts.get("H7", 0) + 1):
        s = k & IDX_MASK
        p64(D["H7"]["x30"] + 8 * s, 0x1_00CF056C)
        p64(D["H7"]["x1"] + 8 * s, 0x1_16E0020C)
    for key, v in zip(("pd_pixel", "mode", "pgain", "int_cand", "plus10"), pastop):
        p32(D["H7"][key], v)
    return bytes(raw)


def self_test():
    print("=== read_v61 self-test（离线，不连相机）===")
    ok = fail = 0

    def ck(name, cond):
        nonlocal ok, fail
        if cond:
            ok += 1
            print("  [PASS]", name)
        else:
            fail += 1
            print("  [FAIL]", name)

    j = judge(decode(_mk()))
    ck("1 全 0 ⇒ STATPAS_NOT_CALLED 且 6 个 flag 全 False",
       j["verdict"] == "STATPAS_NOT_CALLED" and not any(j["flags"].values()))
    j = judge(decode(_mk({"H1": 3})))
    ck("2 H1=3 ⇒ STATPAS_CALLED + CE_NOT_RUN", j["verdict"] == "CE_NOT_RUN"
       and j["statpas_called"] and not j["ce_ran"])
    j = judge(decode(_mk({"H1": 4, "H2": 9})))
    ck("3 H1/H2 ⇒ CE_RAN + 解释句（CE 执行但事件/环空）",
       j["verdict"] == "CE_RAN" and j["ce_ran"] and not j["publish_ran"]
       and any("CE 配置已执行" in r for r in j["reasons"]))
    j = judge(decode(_mk({"H1": 4, "H2": 456, "H7": 3})))
    ck("4 CE=456 + H7 TOP_Ctrl ⇒ PASTOP_DOWNLOAD_RAN 且给 pastop 参数解释",
       j["pastop_download_ran"] and j["counts"]["H2"] == 456
       and any("TOP_Ctrl 已下装" in r for r in j["reasons"]))
    j = judge(decode(_mk({"H1": 4, "H2": 4, "H6": 4},
                         rec=dict(f1c68=0x1_17B760, f1c6c=1, fc98=1, fca4=0))))
    ck("5 End gate 8/8 组且有 1C6C≠0 ⇒ gate_pass=4 / nonnull=4 / output_enable=4",
       j["end_gate"]["groups"] == 4 and j["end_gate"]["gate_pass"] == 4
       and j["end_gate"]["nonnull_desc"] == 4 and j["end_gate"]["output_enable"] == 4)
    j = judge(decode(_mk({"H1": 4, "H2": 4, "H6": 2},
                         rec=dict(f1c68=0, f1c6c=0, fc98=0, fca4=0))))
    ck("6 End 1C6C 全 0 ⇒ gate_pass=0 且 reasons 指出 param+0x90=NULL",
       j["end_gate"]["gate_pass"] == 0
       and any("1C6C==0" in r for r in j["reasons"]))
    j = judge(decode(_mk({"H1": 4, "H2": 4, "H6": 1},
                         rec=dict(f1c68=0, f1c6c=1, fc98=0, fca4=0))))
    ck("7 1C6C≠0 但 1C68==0 ⇒ reasons 指出描述符未回填",
       any("1C68==0" in r for r in j["reasons"]))
    j = judge(decode(_mk({"H1": 4, "H2": 4, "H3": 2, "H5": 2})))
    ck("8 事件 setter + 发布链都跑 ⇒ 两个 flag True 且无\"CE 配置已执行但\"解释",
       j["event_setter_called"] and j["publish_ran"]
       and not any("CE 配置已执行" in r for r in j["reasons"]))
    j = judge(decode(_mk({"H1": 2}, badmagic=("H3",))))
    ck("9 H3 magic 坏 ⇒ EVENT_SETTER_CALLED=False",
       not j["event_setter_called"] and j["flags"]["H3"] is False)
    d = decode(_mk({"H1": 9, "H2": 9, "H3": 9, "H5": 9, "H6": 9, "H7": 9}))
    ck("10 count=9 ⇒ used=8 槽 / idx=1",
       all(d[t]["used"] == list(range(8)) and d[t]["idx"] == 1 for t in TAGS))
    d = decode(_mk({"H6": 1}))
    g = d["H6"]["groups"][1]
    ck("11 H6 组 1 字段解码 = 1C68/1C6C/C98/CA4",
       g["f1c68"] == 0x1_17B760 and g["f1c6c"] == 1 and g["fc98"] == 1 and g["fca4"] == 0)
    d = decode(_mk({"H7": 1}))
    ck("12 H7 pastop 5×u32 解码 = (1,1,0,2,2)",
       d["H7"]["pastop"] == dict(pd_pixel=1, mode=1, pgain=0, int_cand=2, plus10=2))
    j = judge(decode(_mk({"H1": 1, "H2": 1})), gate={"cave_new": False})
    ck("13 live 门禁 FAIL 进入 reasons",
       any("live 门禁 FAIL" in r for r in j["reasons"]))
    ck("14 读范围 = 0x1000..0x1700（0x700B）",
       META["hole"]["read_range"] == [0x1000, 0x1700] and len(_mk()) == 0x700)
    ck("15 json 判读标签齐全（6 个）",
       META["judge"]["labels"] == ["STATPAS_CALLED", "CE_RAN", "EVENT_SETTER_CALLED",
                                   "PUBLISH_RAN", "PASTOP_DOWNLOAD_RAN", "END_GATE"])
    ck("16 洞布局与 build json 一致（43 项）", len(_LAYOUT) == 43)
    print("\n=== self-test：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


# ================================================================ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="", help="把结果另存 read_v61_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    ap.add_argument("--no-live", action="store_true", help="跳过 cave/hook live 门禁回读")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    import el3warm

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
        gate = {}
        print("=== live 门禁（v6.1：2 cave + 6 hook）===")
        if not a.no_live:
            lv = rd(cam, V60_PA, V60_LEN, "cave_v60")
            gate["cave_v60"] = lv == C_V60
            print("  cave_v60 %#011x len %d: %s"
                  % (V60_PA, V60_LEN, "OK(本包/v6.0)" if gate["cave_v60"]
                     else ("stock 全零（未装）" if not any(lv) else "!! 未知")))
            lv = rd(cam, NEW_PA, NEW_LEN, "cave_new")
            gate["cave_new"] = lv == C_NEW
            print("  cave_new %#011x len %d: %s"
                  % (NEW_PA, NEW_LEN, "OK(本包)" if gate["cave_new"]
                     else ("stock 全零（未装）" if not any(lv) else "!! 未知")))
            for t in TAGS:
                lv = rd(cam, SITE_PA[t], 4, "hook_" + t)
                gate["hook_" + t] = lv == NEWB[t]
                print("  hook_%-2s file %#08x: %s %s"
                      % (t, int(HOOKS[t]["file"]), lv.hex(),
                         "OK(b→cave)" if gate["hook_" + t] else
                         ("stock（未装）" if lv == STOCK[t] else "!! 未知")))
        raw = rd(cam, HOLE_PA + BEGIN, END - BEGIN, "hole")
        if a.raw:
            print("\nraw hole %#x + %#x..%#x: %s" % (HOLE_PA, BEGIN, END, raw.hex()))
        d = decode(raw)
        j = judge(d, gate)
        print("\n=== 读洞 PA %#x + %#x..%#x（6 个洞区）===" % (HOLE_PA, BEGIN, END))
        TITLES = dict(H1="H1 StatPas 入口", H2="H2 CE 配置写点", H3="H3 事件状态 setter",
                      H5="H5 PD 环 valid 置位者", H6="H6 End 描述符采样",
                      H7="H7 CE_STAT_PAS_TOP_Ctrl")
        for t in TAGS:
            x = d[t]
            print("  %-2s %-22s magic=%#06x count=%-6d idx=%d 槽=%s  %s"
                  % (t, TITLES[t], x["magic"], x["count"], x["idx"], x["used"],
                     "已执行" if j["flags"][t] else "未执行"))
        if d["H1"]["samples"]:
            print("  H1 %-3s %-18s %-18s %-18s" % ("槽", "x0(ctx)", "x1", "x30(LR)"))
            for s, v in d["H1"]["samples"].items():
                print("  H1 %-3d %-18#x %-18#x %-18#x" % (s, v["x0"], v["x1"], v["x30"]))
        if d["H3"]["samples"]:
            print("  H3 %-3s %-14s %-14s %-14s %-14s %-14s"
                  % ("槽", "x0", "x1", "x2", "x3", "x30"))
            for s, v in d["H3"]["samples"].items():
                print("  H3 %-3d %-14#x %-14#x %-14#x %-14#x %-14#x"
                      % (s, v["x0"], v["x1"], v["x2"], v["x3"], v["x30"]))
        if d["H5"]["samples"]:
            print("  H5 %-3s %-18s %-18s" % ("槽", "x0(frame)", "x30(LR)"))
            for s, v in d["H5"]["samples"].items():
                print("  H5 %-3d %-18#x %-18#x" % (s, v["x0"], v["x30"]))
        if d["H7"]["samples"]:
            print("  H7 %-3s %-18s %-18s" % ("槽", "x1(pastop_ctrl)", "x30(LR)"))
            for s, v in d["H7"]["samples"].items():
                print("  H7 %-3d %-18#x %-18#x" % (s, v["x1"], v["x30"]))
        print("\n=== End 描述符 8 组原始 dump（u32；组号=槽号，count 覆盖的槽才有效）===")
        print("  %-3s %-18s %-12s %-12s %-12s %-12s"
              % ("槽", "x24(record)", "u32[+1C68]", "u32[+1C6C]", "u32[+C98]", "u32[+CA4]"))
        for s in range(8):
            g = d["H6"]["groups"].get(s)
            if g is None:
                print("  %-3d %-18s %-12s %-12s %-12s %-12s"
                      % (s, "-", "-", "-", "-", "-"))
            else:
                print("  %-3d %-18#x %#012x %#012x %#012x %#012x"
                      % (s, g["x24"], g["f1c68"], g["f1c6c"], g["fc98"], g["fca4"]))
        print("  H6 区原始 hex（0x1500..0x15D0）: %s"
              % raw[D["H6"]["magic"] - BEGIN:D["H6"]["fca4"] - BEGIN + 0x20].hex())
        if j["pastop_download_ran"]:
            p = d["H7"]["pastop"]
            print("  H7 pastop_ctrl 参数：pd_pixel(+0)=%d mode(+4)=%d pgain(+8)=%d "
                  "+0xC=%d int_mode(+0x10)=%d"
                  % (p["pd_pixel"], p["mode"], p["pgain"], p["int_cand"], p["plus10"]))
        print("\n=== 判读 ===")
        for k in ("statpas_called", "ce_ran", "event_setter_called", "publish_ran",
                  "pastop_download_ran", "end_gate"):
            v = j[k]
            print("  %-22s = %s" % (k, ("%d 组/ gate_pass=%d" %
                                        (v["groups"], v["gate_pass"])) if k == "end_gate" else v))
        print("  verdict = %s" % j["verdict"])
        print("  %s" % j["label"])
        for r in j["reasons"]:
            print("  · %s" % r)
        if j["inconsistent"]:
            for r in j["inconsistent"]:
                print("  ! %s" % r)
        snap = dict(label=a.label, gate=gate, decode=d, judge=j)
        out = HERE / ("read_v61%s.json" % ("_" + a.label if a.label else ""))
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

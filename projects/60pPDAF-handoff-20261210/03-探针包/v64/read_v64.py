#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v64.py -- v6.4「fill 未触发层级判别」判读：live 门禁 + 4 洞解码 + L2/L3 结论

用法（仓库根执行；服务模式 2370，本轮录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v64/read_v64.py
  .venv-mac/bin/python work/s9port/probe/v64/read_v64.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v64/read_v64.py --self-test   # 离线自测

只读对象：
  live 门禁   cave_v64（file 0x2200） + 4 个 hook（0x89C0E0/0x89F9CC/0x89FD8C/0x89D458）
              + E1（0x89F834，上下文：不装 E1 ⇒ 门 B 输入恒 0，L0）
  洞 0x1A00   M  monitor 入口：magic 0xDADA / count / x0(ctx) / ctx+0x30 / ctx+0x3C / ring[8]
  洞 0x1B00   R1 request[8] 装载：magic 0xDBDB / count / x28 / req8 / ring[16]
  洞 0x1C00   R2 request[8] 比较：magic 0xDCDC / count / w0 / ring[16]
  洞 0x1D00   B  门 B：magic 0xDDDD / count / w1 / pass_count / x19 / x20 / ctx30 / ctx3C / ring[8]

判读码：
  MONITOR_NOT_CALLED : M count == 0 ⇒ monitor 本轮从未被调用（L2 上游）
  MONITOR_CALLED     : M count > 0
  REQ8_VALUES        : R1 ring 的 request[8] 值分布（monitor 分派阶段 = 0x64/0x66/0x67/0x68）
  GATE_B_PASS_RATIO  : 门 B 通过率 = pass_count / count（w1 != 0）
  结论句「fill 未触发最可能层级 = L2 / L3 / L2→L3 之间 / 门 B 已过（下游）」

注意 ring 语义：count 先 ++ 再 idx=count&mask ⇒ 第 k 次写槽 k&mask（首次写槽 1，槽 0 要等第 mask+1 次）。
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
META = json.loads((HERE / "build_v64.json").read_text())
CAVE = (HERE / "cave_v64.bin").read_bytes()

APP_PA = int(META["app"]["pa"], 16)
CAVE_PA = int(META["cave"]["pa"], 16)
HOLES = {k: dict(off=int(v["off"], 16), magic=int(v["magic"], 16), name=v["name"])
         for k, v in META["hole"]["layout"].items()}
HOLE_PA = int(META["hole"]["pa"], 16)
HOOKS = META["hooks"]
E1 = dict(file=0x89F834, stock="60260034", new="1f2003d5",
          name="E1 cbz ctx+0x30 → NOP（门 B 的必要条件）")
DISPATCH_REQ8 = (0x64, 0x66, 0x67, 0x68)   # monitor 调用点的 request[8] 阶段
R1_MASK, M_MASK, B_MASK, R2_MASK = 15, 7, 7, 15


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def _g4(raw, off):
    return struct.unpack_from("<I", raw, off)[0]


def _g8(raw, off):
    return struct.unpack_from("<Q", raw, off)[0]


def decode(raw):
    """raw = 4 洞连续区（相对 0x1A00 起，0x1D80 内）。返回各洞解码 dict。"""
    out = {}
    m = HOLES["M"]
    ring_m = [_g4(raw, 0x40 + 4 * i) for i in range(8)] if len(raw) >= 0x60 else []
    out["M"] = dict(magic=_g4(raw, 0), count=_g4(raw, 4), ctx=_g8(raw, 8),
                    ctx30=_g4(raw, 0x10), ctx3C=_g4(raw, 0x14), ring=ring_m)
    r1 = HOLES["R1"]
    base = r1["off"] - m["off"] if False else 0x100
    out["R1"] = dict(magic=_g4(raw, base), count=_g4(raw, base + 4),
                     x28=_g8(raw, base + 8), req8=_g4(raw, base + 0x10),
                     ring=[_g4(raw, base + 0x40 + 4 * i) for i in range(16)])
    base = 0x200
    out["R2"] = dict(magic=_g4(raw, base), count=_g4(raw, base + 4),
                     w0=_g4(raw, base + 8),
                     ring=[_g4(raw, base + 0x40 + 4 * i) for i in range(16)])
    base = 0x300
    out["B"] = dict(magic=_g4(raw, base), count=_g4(raw, base + 4),
                    w1=_g4(raw, base + 8), pass_count=_g4(raw, base + 0xC),
                    x19=_g8(raw, base + 0x10), x20=_g8(raw, base + 0x18),
                    ctx30=_g4(raw, base + 0x20), ctx3C=_g4(raw, base + 0x24),
                    ring=[_g8(raw, base + 0x40 + 8 * i) for i in range(8)])
    return out


def used_slots(count, mask):
    if count <= 0:
        return []
    if count >= mask + 1:
        return [(k, k & mask) for k in range(count - mask, count + 1)]
    return [(k, k & mask) for k in range(1, count + 1)]


def ring_values(d, count, mask, base_off, width=4):
    """计数覆盖到的槽值（按写入先后），去掉从未写的槽。"""
    vals = []
    for k, slot in used_slots(count, mask):
        v = d["ring"][slot]
        vals.append(v & 0xFFFFFFFF if width == 4 else v)
    return vals


def top(counter, n=6):
    return [dict(value=hex(v), count=c, pct=round(100.0 * c / max(1, sum(counter.values())), 1))
            for v, c in counter.most_common(n)]


def judge(dec, gate=None):
    """返回 dict(verdict, codes, reasons, flags, conclusion)。只读数据判层级。"""
    gate = gate or {}
    reasons, codes, flags = [], {}, {}
    M, R1, R2, B = dec["M"], dec["R1"], dec["R2"], dec["B"]
    holes_ok = {
        "M": M["magic"] == 0xDADA, "R1": R1["magic"] == 0xDBDB,
        "R2": R2["magic"] == 0xDCDC, "B": B["magic"] == 0xDDDD}
    hooks_ok = all(gate.get("hook_" + k, True) for k in ("M", "R1", "R2", "B"))
    cave_ok = gate.get("cave", True)
    e1_on = gate.get("e1", None)

    # ---- 编码主判 ----
    mon_not_called = (M["magic"] == 0xDADA and M["count"] == 0) or not holes_ok["M"]
    codes["MONITOR_NOT_CALLED"] = bool(mon_not_called)
    codes["MONITOR_CALLED"] = not mon_not_called and M["count"] > 0

    # request[8] 分布（R1/R2 ring）
    refs = {}
    if holes_ok["R1"] and R1["count"] > 0:
        vals = ring_values(R1, R1["count"], R1_MASK, 0x40)
        cnt = Counter(vals)
        refs["R1"] = dict(count=R1["count"], last=R1["req8"], x28=R1["x28"],
                          top=top(cnt), distinct=len(cnt),
                          hit_dispatch=any(v in DISPATCH_REQ8 for v in cnt))
        flags["REQ8_HAS_DISPATCH_VALUE"] = refs["R1"]["hit_dispatch"]
    else:
        refs["R1"] = dict(count=R1["count"], last=R1["req8"], top=[], note="R1 未执行/未安装")
        flags["REQ8_HAS_DISPATCH_VALUE"] = False
    if holes_ok["R2"] and R2["count"] > 0:
        vals = ring_values(R2, R2["count"], R2_MASK, 0x40)
        cnt = Counter(vals)
        refs["R2"] = dict(count=R2["count"], last=R2["w0"], top=top(cnt), distinct=len(cnt))
    else:
        refs["R2"] = dict(count=R2["count"], last=R2["w0"], top=[], note="R2 未执行/未安装")
    codes["REQ8_VALUES"] = refs["R2"]["top"] + refs["R1"]["top"]

    # ---- 门 B ----
    b_ratio = None
    if holes_ok["B"] and B["count"] > 0:
        b_ratio = B["pass_count"] / B["count"]
        flags["GATE_B_REACHED"] = True
        flags["GATE_B_PASS"] = B["pass_count"] > 0
        flags["GATE_B_ALL_FAIL"] = B["pass_count"] == 0
        ring_b = ring_values(B, B["count"], B_MASK, 0x40, width=8)
        ctx3c_hist = Counter([(v >> 32) & 0xFFFFFFFF for v in ring_b])
        w1_hist = Counter([v & 0xFFFFFFFF for v in ring_b])
        refs["B"] = dict(count=B["count"], last_w1=B["w1"], pass_count=B["pass_count"],
                         ratio=round(b_ratio, 4), x19=B["x19"], x20=B["x20"],
                         ctx30=B["ctx30"], ctx3C=B["ctx3C"],
                         w1_top=top(w1_hist), ctx3C_top=top(ctx3c_hist))
        codes["GATE_B_PASS_RATIO"] = b_ratio
    else:
        flags["GATE_B_REACHED"] = False
        flags["GATE_B_PASS"] = False
        flags["GATE_B_ALL_FAIL"] = False
        refs["B"] = dict(count=B["count"], last_w1=B["w1"], pass_count=B["pass_count"],
                         ratio=None, note="门 B 未执行（洞 magic 不符或 count=0）")
        codes["GATE_B_PASS_RATIO"] = None

    # ---- M→B 到达率 ----
    if M["count"] > 0 and B["count"] > 0:
        refs["reach"] = dict(m_to_b=B["count"] / M["count"],
                             b_ratio=b_ratio)
    else:
        refs["reach"] = dict(m_to_b=None, b_ratio=b_ratio)

    # ---- 结论（fill 未触发最可能层级）----
    conclusion, level = "", ""
    if not cave_ok or not hooks_ok:
        level = "PROBE_NOT_INSTALLED"
        conclusion = ("探针未完整安装（cave/hook live 门禁失败）⇒ 本轮洞数据不可用；"
                      "先确认 stage/ARM/DONE 与电源周期")
    elif codes["MONITOR_NOT_CALLED"]:
        level = "L2"
        if not flags["REQ8_HAS_DISPATCH_VALUE"]:
            conclusion = ("L2（上游）：monitor 0 次调用，且 request[8] 分布中无 0x64/0x66/0x67/0x68 ⇒ "
                          "VdOut 请求阶段本身未到达 monitor 分派（fill 未触发的层级 = L2）")
        else:
            conclusion = ("L2（存疑）：request[8] 出现过 0x64/0x66/0x67/0x68 但 monitor 0 次调用 ⇒ "
                          "查 3 个 monitor 调用点/更上游分派（仍属 L2）")
    elif not flags["GATE_B_REACHED"]:
        level = "L2→L3 之间（monitor 内早退）"
        conclusion = ("介于 L2/L3：monitor 被调用 %d 次但链未到达门 B（0x89D458 计数 0）⇒ "
                      "monitor 内更早的状态门/分支提前离开，fill 未触发层级 = monitor 内部早退（L2 调用路径）"
                      % M["count"])
    elif flags["GATE_B_ALL_FAIL"]:
        level = "L3"
        if e1_on is False:
            conclusion = ("L3（且 L0 已否）：门 B 到达 %d 次但通过 0 次（w1=0），且 E1 未装 ⇒ "
                          "ctx+0x3C..0x3F 恒 0，fill 未触发层级 = L0/L3（先恢复 E1）"
                          % B["count"])
        elif B["ctx3C"] == 0:
            conclusion = ("L3：门 B 到达 %d 次但通过 0 次（w1=0，ctx+0x3C..0x3F=0）⇒ "
                          "E1 已装时说明 monitor 内 G2（0x89B050）/h1v3 SDM +0x8E 清掉了 pas ⇒ "
                          "fill 未触发最可能层级 = L3（门 B 未通过）" % B["count"])
        else:
            conclusion = ("L3：门 B 通过率 0（w1=0），但 ctx+0x3C 采样非 0（时序/现场差异）⇒ "
                          "fill 未触发最可能层级 = L3（门 B 未通过，查采样时序）")
    elif flags["GATE_B_PASS"]:
        level = "门 B 已过 ⇒ 下游（非 L2/L3 门）"
        conclusion = ("门 B 已通过（%d/%d = %.1f%%）⇒ fill 未触发不在 L2（monitor 调用）也不在 L3 门 B；"
                      "看下游 fill 实现 0xD4BB90 的 5 道数据门 / msg+4 / 全局 bit0x1000 / memcpy 计数"
                      % (B["pass_count"], B["count"], 100.0 * b_ratio))
    else:
        level = "UNKNOWN"
        conclusion = "洞数据不完整，无法判层级（看 reasons）"

    reasons.append("洞 magic：M=%#x R1=%#x R2=%#x B=%#x（期望 0xDADA/0xDBDB/0xDCDC/0xDDDD）"
                   % (M["magic"], R1["magic"], R2["magic"], B["magic"]))
    reasons.append("M count=%d（monitor 调用次数）；ctx 最新=%#x ctx+0x30=%#x ctx+0x3C=%#x"
                   % (M["count"], M["ctx"], M["ctx30"], M["ctx3C"]))
    reasons.append("R1 count=%d req8 最新=%#x；R2 count=%d w0 最新=%#x"
                   % (R1["count"], R1["req8"], R2["count"], R2["w0"]))
    if flags["GATE_B_REACHED"]:
        reasons.append("门 B count=%d pass_count=%d 通过率=%.1f%%；ctx3C 样本分布=%s"
                       % (B["count"], B["pass_count"], 100.0 * b_ratio,
                          refs["B"].get("ctx3C_top")))
    else:
        reasons.append("门 B count=%d（未到达/未执行）" % B["count"])
    if M["count"] > 0 and B["count"] > 0:
        reasons.append("monitor→门 B 到达率 = %d/%d = %.1f%%"
                       % (B["count"], M["count"], 100.0 * refs["reach"]["m_to_b"]))
    if not holes_ok["M"] or not hooks_ok:
        reasons.append("!! live 门禁未全过：cave=%s hooks=%s E1=%s（--raw 看原始字节）"
                       % (cave_ok, hooks_ok, e1_on))
    return dict(level=level, conclusion=conclusion, codes=codes, flags=flags,
                reasons=reasons, refs=refs)


# ================================================================ 自测
def _mk_raw(m_count=3, r1=None, r2=None, b=None, m_ctx=None):
    raw = bytearray(0x400)
    m_ctx = m_ctx or []
    if m_count is not None:
        struct.pack_into("<II", raw, 0x00, 0xDADA, m_count)
        struct.pack_into("<Q", raw, 0x08, 0x1_16000000)
        struct.pack_into("<I", raw, 0x10, 0x00)
        struct.pack_into("<I", raw, 0x14, 0x01010101)
        for k, v in (m_ctx or []):
            struct.pack_into("<I", raw, 0x40 + 4 * (k & 7), v)
    if r1 is not None:
        vals, count = r1
        struct.pack_into("<II", raw, 0x100, 0xDBDB, count)
        struct.pack_into("<Q", raw, 0x108, 0x1_16E00000)
        struct.pack_into("<I", raw, 0x110, vals[-1] if vals else 0)
        for k, v in enumerate(vals):
            struct.pack_into("<I", raw, 0x140 + 4 * ((k + 1) & 15), v)
    if r2 is not None:
        vals, count = r2
        struct.pack_into("<II", raw, 0x200, 0xDCDC, count)
        struct.pack_into("<I", raw, 0x208, vals[-1] if vals else 0)
        for k, v in enumerate(vals):
            struct.pack_into("<I", raw, 0x240 + 4 * ((k + 1) & 15), v)
    if b is not None:
        (w1s, count), extra = b, b
        passc = sum(1 for v in w1s if v)
        struct.pack_into("<IIII", raw, 0x300, 0xDDDD, count, w1s[-1] if w1s else 0, passc)
        struct.pack_into("<QQ", raw, 0x310, 0x1_16000000, 0x1_16000010)
        struct.pack_into("<II", raw, 0x320, 0x11, 0x01010101 if passc else 0)
        for k, v in enumerate(w1s):
            pack = ((0x01010101 if v else 0) << 32) | v
            struct.pack_into("<Q", raw, 0x340 + 8 * ((k + 1) & 7), pack)
    return bytes(raw)


def self_test():
    print("=== read_v64.py 自测（离线）===")
    ok = fail = 0

    def ck(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
        print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))

    # 1) 解码
    raw = _mk_raw(m_count=3, r1=([0x66, 0x64, 0x67], 3), r2=([0x30, 0x64], 2),
                  b=([1, 1, 0], 3))
    d = decode(raw)
    ck("解码 M magic/count", d["M"]["magic"] == 0xDADA and d["M"]["count"] == 3)
    ck("解码 R1 req8 最新 0x67", d["R1"]["req8"] == 0x67)
    ck("解码 R2 count=2", d["R2"]["count"] == 2)
    ck("解码 B pass_count=2", d["B"]["pass_count"] == 2)
    # 2) ring 语义（count 先 ++ 再 idx=count&mask ⇒ 第 k 次写槽 k&mask）
    raw = _mk_raw(m_count=0)
    d = decode(raw)
    j = judge(d, gate=dict(cave=True, hook_M=True, hook_R1=True, hook_R2=True, hook_B=True, e1=True))
    ck("MONITOR_NOT_CALLED：M count=0", j["codes"]["MONITOR_NOT_CALLED"] is True)
    ck("层级 = L2", j["level"] == "L2", j["level"])
    ck("结论句含 L2", "L2" in j["conclusion"])
    # 3) M 被调、B 未到 ⇒ L2→L3
    raw = _mk_raw(m_count=5, r1=([0x66], 1), r2=None, b=([], 0))
    d = decode(raw)
    j = judge(d, gate=dict(cave=True, hook_M=True, hook_R1=True, hook_R2=True, hook_B=True, e1=True))
    ck("M>0 且 B=0 ⇒ 介于 L2/L3（monitor 内早退）", "早退" in j["level"], j["level"])
    # 4) 门 B 到达但全失败 ⇒ L3
    raw = _mk_raw(m_count=5, r1=([0x64], 1), r2=([0x64], 1), b=([0, 0, 0], 3))
    d = decode(raw)
    j = judge(d, gate=dict(cave=True, hook_M=True, hook_R1=True, hook_R2=True, hook_B=True, e1=True))
    ck("门 B 全失败 ⇒ L3", j["level"] == "L3", j["level"])
    ck("GATE_B_PASS_RATIO = 0.0", j["codes"]["GATE_B_PASS_RATIO"] == 0.0)
    ck("REQ8_VALUES 含 0x64", any(t["value"] == "0x64" for t in j["codes"]["REQ8_VALUES"]))
    # 5) 门 B 通过 ⇒ 下游
    raw = _mk_raw(m_count=5, r1=([0x66, 0x66], 2), r2=([0x66], 1), b=([1, 1, 1, 1], 4))
    d = decode(raw)
    j = judge(d, gate=dict(cave=True, hook_M=True, hook_R1=True, hook_R2=True, hook_B=True, e1=True))
    ck("门 B 通过率 100% ⇒ 结论非 L2/L3 门 B", "门 B 已过" in j["level"], j["level"])
    ck("GATE_B_PASS_RATIO = 1.0", j["codes"]["GATE_B_PASS_RATIO"] == 1.0)
    ck("REQ8 命中分派值标记 = True", j["flags"]["REQ8_HAS_DISPATCH_VALUE"] is True)
    # 6) 未装探针
    raw = _mk_raw(m_count=None)
    d = decode(raw)
    j = judge(d, gate=dict(cave=False, hook_M=False, hook_R1=False, hook_R2=False, hook_B=False, e1=False))
    ck("探针未安装 ⇒ PROBE_NOT_INSTALLED", j["level"] == "PROBE_NOT_INSTALLED")
    # 7) 部分：M 调用但 R1=0（request[8] 阶段未到）
    raw = _mk_raw(m_count=2, r1=([], 0), b=([], 0))
    d = decode(raw)
    j = judge(d, gate=dict(cave=True, hook_M=True, hook_R1=True, hook_R2=True, hook_B=True, e1=True))
    ck("M>0 但 R1=0/B=0 ⇒ 仍判 monitor 内早退", "早退" in j["level"])
    # 8) E1 未装 + 门 B 全失败 ⇒ L0/L3 提示
    raw = _mk_raw(m_count=3, b=([0, 0], 2))
    d = decode(raw)
    j = judge(d, gate=dict(cave=True, hook_M=True, hook_R1=True, hook_R2=True, hook_B=True, e1=False))
    ck("E1 未装 + 门 B 全失败 ⇒ 结论提示 L0/恢复 E1",
       "E1" in j["conclusion"] and "L3" in j["level"])
    # 9) 常量
    ck("分派阶段常量 = (0x64,0x66,0x67,0x68)", DISPATCH_REQ8 == (0x64, 0x66, 0x67, 0x68))
    ck("4 洞 magic 常量正确",
       [HOLES[k]["magic"] for k in ("M", "R1", "R2", "B")] == [0xDADA, 0xDBDB, 0xDCDC, 0xDDDD])
    ck("live 允许集合：hook 含 stock 与本包", all(
        HOOKS[k]["orig_le"] in HOOKS[k]["live_ok"] and HOOKS[k]["new_le"] in HOOKS[k]["live_ok"]
        for k in HOOKS))
    ck("E1 原字/补丁字", E1["stock"] == "60260034" and E1["new"] == "1f2003d5")
    print("=== 结果：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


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
    ap.add_argument("--label", default="", help="另存 read_v64_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印 4 洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    import el3warm
    cam = el3warm.Cam(cap48=4000)
    cam.pace = 0.01
    snap = dict(label=a.label, version="v6.4")
    try:
        print("=== live 门禁（cave_v64 + 4 hook + E1）===")
        gate = {}
        lv = live_rd(cam, CAVE_PA, len(CAVE), "cave")
        gate["cave"] = lv == CAVE
        print("  cave_v64  %#011x len %d: %s" % (CAVE_PA, len(CAVE),
              "OK" if gate["cave"] else "!! 非本包（stock 零或旧内容）"))
        for k in ("M", "R1", "R2", "B"):
            h = HOOKS[k]
            pa = hx(h["site_pa"])
            lv = live_rd(cam, pa, 4, "hook_" + k)
            gate["hook_" + k] = lv.hex() == h["new_le"]
            print("  hook_%-2s   file %#08x: %s %s" % (k, h["file"], lv.hex(),
                  "OK(本包 b)" if gate["hook_" + k] else
                  ("stock（未装）" if lv.hex() == h["orig_le"] else "!! 未知值")))
        v = live_rd(cam, APP_PA + E1["file"], 4, "E1")
        gate["e1"] = (v.hex() == E1["new"]) if v.hex() in (E1["stock"], E1["new"]) else None
        print("  E1（上下文）file 0x%06X: %s %s" % (E1["file"], v.hex(),
              "已装（NOP）" if v.hex() == E1["new"] else
              ("stock（未装 ⇒ 门 B 输入恒 0/L0）" if v.hex() == E1["stock"] else "!! 未知")))

        print("\n=== 4 洞（PA %#x..，0x1A00..0x1D80）===" % HOLE_PA)
        raw = live_rd(cam, HOLE_PA + HOLES["M"]["off"], 0x380, "holes")
        if a.raw:
            for k in ("M", "R1", "R2", "B"):
                off = HOLES[k]["off"] - HOLES["M"]["off"]
                print("  %s raw: %s" % (k, raw[off:off + 0x80].hex()))
        dec = decode(raw)
        M, R1, R2, B = dec["M"], dec["R1"], dec["R2"], dec["B"]
        print("  M  flow 0x1A00: magic=%#06x count=%d ctx=%#x ctx+0x30=%#x ctx+0x3C=%#x"
              % (M["magic"], M["count"], M["ctx"], M["ctx30"], M["ctx3C"]))
        print("  R1 flow 0x1B00: magic=%#06x count=%d x28=%#x req8=%#x"
              % (R1["magic"], R1["count"], R1["x28"], R1["req8"]))
        print("  R2 flow 0x1C00: magic=%#06x count=%d w0=%#x"
              % (R2["magic"], R2["count"], R2["w0"]))
        print("  B  flow 0x1D00: magic=%#06x count=%d w1=%#x pass_count=%d"
              % (B["magic"], B["count"], B["w1"], B["pass_count"]))
        j = judge(dec, gate)

        print("\n=== 判读码 ===")
        print("  MONITOR_NOT_CALLED = %s" % j["codes"]["MONITOR_NOT_CALLED"])
        print("  MONITOR_CALLED     = %s" % j["codes"]["MONITOR_CALLED"])
        print("  REQ8_VALUES        = R1 top %s；R2 top %s"
              % (j["refs"]["R1"].get("top"), j["refs"]["R2"].get("top")))
        print("  GATE_B_PASS_RATIO  = %s（%d/%d）"
              % ("%.1f%%" % (100 * j["codes"]["GATE_B_PASS_RATIO"])
                 if j["codes"]["GATE_B_PASS_RATIO"] is not None else "N/A",
                 B["pass_count"], B["count"]))
        if j["refs"]["R1"].get("hit_dispatch") is not None:
            print("  request[8] 是否出现 monitor 分派阶段(0x64/0x66/0x67/0x68) = %s"
                  % j["flags"]["REQ8_HAS_DISPATCH_VALUE"])
        print("\n=== 说明 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("\n★ fill 未触发最可能层级 = %s" % j["level"])
        print("  " + j["conclusion"])
        print("\n  判据链：MONITOR_CALLED=%s → 门 B 到达=%s → 门 B 通过率=%s"
              % (j["codes"]["MONITOR_CALLED"], j["flags"]["GATE_B_REACHED"],
                 j["codes"]["GATE_B_PASS_RATIO"]))

        snap["gate"] = gate
        snap["raw"] = raw.hex()
        snap["decoded"] = dec
        snap["judge"] = j
    finally:
        try:
            cam.close()
        except Exception:
            pass

    if a.label:
        out = HERE / ("read_v64_%s.json" % a.label)
        out.write_text(json.dumps(snap, ensure_ascii=False, indent=1, default=str))
        print("\n已保存 %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

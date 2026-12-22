#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v63.py -- v6.3「End 前重填 PAS 描述符」判读：live 门禁 + 洞解码 + PD 数据面

用法（仓库根执行；服务模式 2370，60p 录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v63/read_v63.py
  .venv-mac/bin/python work/s9port/probe/v63/read_v63.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v63/read_v63.py --baseline read_v63_prev.json
  .venv-mac/bin/python work/s9port/probe/v63/read_v63.py --self-test   # 离线自测

只读对象：
  live 门禁  cave_fill / cave_end / hook_fill / hook_end / E1 / E2（+h1v3 可选核对）
  0xF00 洞   v6.3 End 重填采样（cave_end_new 写）：magic/count/idx/fill_count/msg/
             flags/rec/gate_before/gate_after/msg_used
  v6.x 洞    H2 0x1100（CE 配置写计数）/ H5 0x1400（PD 发布计数）/
             H6 旧 0x1500（v6.1 旧 End 采样；本 boot 被本包 hook 替换 ⇒ 不再更新）
  PD 数据面  A6654/A6658、pdobj+0x98、pdobj+0xC0、ctx+0x6C/+8、DEDUPE、
             PD 16 槽环 u8 写索引 + 前 4 槽 valid/key（deep_ring_format ◆）

判读码（互斥主判 + 组合 flag）：
  END_GATE_OPEN : End 时 gate_before 已非 0（描述符本轮存活，无需重填）
  REFILL_RAN    : 任一有效样本 flags bit0=1 / gate_after!=0（重填生效 ⇒ End 输出非 NULL）
  REFILL_NOT_RUN: cave_end 跑过但无任何重填（看 msg/fill_count/守卫）
  EVENT_ON      : A6658 bit1=1 或 A6654 非 0（PAS/PD 使能事件已产生）
  PD_RING_VALID : PD 环前 4 槽任一 valid_u8==1
  PD_DATA       : PD_RING_VALID 且 key == u32[ctx+0x6C]（唯一硬判据；禁止 u32!=0 判 valid）

注意：count 先 ++ 再 idx=count&7 ⇒ 第 k 次执行写组 k&7（首次写组 1）；只判 count 覆盖到的槽。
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
META = json.loads((HERE / "build_v63.json").read_text())
FILL = (HERE / "cave_fill.bin").read_bytes()
END = (HERE / "cave_end.bin").read_bytes()

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
A = META["addresses"]
EVT_A6654 = int(A["evt_a6654"]["pa"], 16)
EVT_A6658 = int(A["evt_a6658"]["pa"], 16)
CTX = int(A["ctx"]["pa"], 16)
PDOBJ = int(A["pdobj"]["pa"], 16)
RING_BASE = int(A["pd_ring"]["base_pa"], 16)
RING_IDX = int(A["pd_ring"]["idx_pa"], 16)
RING_BASE_PTR = int(A["pd_ring"]["base_ptr_pa"], 16)
DEDUPE = int(A["dedupe"]["pa"], 16)
STRIDE = A["pd_ring"]["stride"]
NSLOT = A["pd_ring"]["slots"]

FILL_PA = int(META["caves"]["fill"]["pa"], 16)
END_PA = int(META["caves"]["end"]["pa"], 16)
HOOK_FILL_PA = int(META["hooks"]["fill"]["site_pa"], 16)
HOOK_END_PA = int(META["hooks"]["end"]["site_pa"], 16)
HOOK_FILL_STOCK = bytes.fromhex(META["hooks"]["fill"]["orig_le"])
HOOK_FILL_NEW = bytes.fromhex(META["hooks"]["fill"]["new_le"])
HOOK_END_STOCK = bytes.fromhex(META["hooks"]["end"]["orig_le"])
HOOK_END_PREV = bytes.fromhex(META["hooks"]["end"]["prev_live_le"])   # v6.1 H6 b
HOOK_END_NEW = bytes.fromhex(META["hooks"]["end"]["new_le"])
HOOK_END_V55 = bytes.fromhex("ce05cb17")   # v5.5 旧 b（更早会话残留；仅识别不期望）
HOLE_PA = int(META["hole"]["pa"], 16)

# 前序修正门禁（E1/E2 是 60p fill 链的必要条件；h1v3 五段只读核对）
E1 = dict(file=0x89F834, stock="60260034", new="1f2003d5", name="E1 cbz->NOP")
E2 = dict(file=0x89BFF0, stock="22144038", new="22008052", name="E2 mov w2,#1")
M7 = ROOT / "work" / "mode7"
SDM10 = dict(file=0x20C3F60, len=192)
H1V3_FOUR = [
    dict(name="map[10]", file=0x20BADD2, len=1, payload_off=192),
    dict(name="TG(10,5994)", file=0x20BDB4C, len=4, payload_off=193),
    dict(name="VdOut[10]", file=0x20BB438, len=44, payload_off=197),
    dict(name="T0[46]", file=0x209E8C8, len=4, payload_off=241),
]

# 洞字段（PA 0x4_1A000000）
D63 = dict(begin=0xF00, end=0x1000, msg=0xF00, magic=0xF08, count=0xF0C, idx=0xF10,
           fill_count=0xF14, flags=0xF20, rec=0xF40, gate_before=0xF80,
           gate_after=0xFA0, msg_used=0xFC0)
MAGIC63 = 0xC9C9
IDX_MASK = 7
# v6.x 洞（只读复用；本包不写）
V6X = dict(
    h2=dict(begin=0x1100, end=0x1200, magic=0x1100, count=0x1104, idx=0x1108,
            magic_v=0xD2D2, name="H2 CE 配置写"),
    h5=dict(begin=0x1400, end=0x1500, magic=0x1400, count=0x1404, idx=0x1408,
            magic_v=0xD5D5, name="H5 PD 发布"),
    h6old=dict(begin=0x1500, end=0x1600, magic=0x1500, count=0x1504, idx=0x1508,
               magic_v=0xD6D6, name="H6 旧 End 采样(v6.1)"),
)


def _g4(raw, off, base):
    return struct.unpack_from("<I", raw, off - base)[0]


def _g8(raw, off, base):
    return struct.unpack_from("<Q", raw, off - base)[0]


def used_slots(count):
    """count 次执行（每次先 ++ 再 idx=count&7）覆盖的槽；返回 [(k, idx)]。"""
    if count <= 0:
        return []
    if count >= 8:
        ks = range(count - 7, count + 1)
    else:
        ks = range(1, count + 1)
    return [(k, k & IDX_MASK) for k in ks]


# ================================================================ 解码
def decode63(raw):
    b = D63["begin"]
    d = dict(magic=_g4(raw, D63["magic"], b), count=_g4(raw, D63["count"], b),
             idx=_g4(raw, D63["idx"], b), fill_count=_g4(raw, D63["fill_count"], b),
             msg=_g8(raw, D63["msg"], b), groups=[], used=[])
    slots = {}
    for k, st in used_slots(d["count"]):
        slots[st] = True
    d["used"] = sorted(slots)
    for i in range(8):
        d["groups"].append(dict(
            i=i, used=i in slots,
            flags=_g4(raw, D63["flags"] + 4 * i, b),
            rec=_g8(raw, D63["rec"] + 8 * i, b),
            gate_before=_g4(raw, D63["gate_before"] + 4 * i, b),
            gate_after=_g4(raw, D63["gate_after"] + 4 * i, b),
            msg_used=_g8(raw, D63["msg_used"] + 8 * i, b)))
    return d


def decode_v6x(raw, spec):
    """H2/H5/H6 旧洞：magic/count/idx。返回 dict（含 ran 标志）。"""
    d = dict(begin=spec["begin"], name=spec["name"],
             magic=_g4(raw, spec["magic"], spec["begin"]),
             count=_g4(raw, spec["count"], spec["begin"]),
             idx=_g4(raw, spec["idx"], spec["begin"]))
    d["ran"] = d["magic"] == spec["magic_v"] and d["count"] > 0
    d["slots"] = [st for _, st in used_slots(d["count"])]
    return d


def ring_slot_pa(base, i):
    return base + (i % NSLOT) * STRIDE


def judge(dec, live, gate_ok=None, base_counts=None, prev_counts=None):
    """返回 {verdict,label,reasons,event_on,pd_ring_valid,pd_data,flags,counters}。"""
    reasons, flags = [], {}
    # ---- EVENT_ON：A6658 bit1 / A6654 非 0 ----
    a54 = live.get("a6654")
    a58 = live.get("a6658")
    ev_bit1 = a58 is not None and ((a58 >> 1) & 1) == 1
    event_on = bool(ev_bit1 or (a54 not in (None, 0)))
    flags["EVENT_ON"] = event_on
    reasons.append("A6654=%s A6658=%s（bit1=%s）"
                   % (hex(a54) if a54 is not None else "读失败",
                      hex(a58) if a58 is not None else "读失败",
                      "1" if ev_bit1 else ("0" if a58 is not None else "?")))
    # ---- PD 环 ----
    ring = live.get("ring") or {}
    idx = ring.get("idx")
    slots = ring.get("slots") or []
    ctx_key = live.get("ctx_key")
    pd_valid_slots = [s for s in slots if s.get("valid") == 1]
    ring_valid = bool(pd_valid_slots)
    pd_data = bool(ring_valid and ctx_key is not None
                   and any(s.get("key") == ctx_key for s in pd_valid_slots))
    flags["PD_RING_VALID"] = ring_valid
    flags["PD_DATA"] = pd_data
    if idx is not None:
        reasons.append("PD 环 idx(u8@0x4_15C8898C)=%s；前 4 槽 valid/key=%s；ctx+0x6C=%s"
                       % (idx, [(s.get("i"), s.get("valid"), hex(s.get("key", 0)))
                                for s in slots],
                          hex(ctx_key) if ctx_key is not None else "读失败"))
        if ring_valid and not pd_data:
            reasons.append("环有 valid=1 但 key 与 ctx+0x6C 不匹配（或 ctx 读失败）⇒ 不算 PD_DATA")
    else:
        reasons.append("PD 环 idx 读取失败（环对象不可映射？）")
    pdobj98 = live.get("pdobj_98")
    reasons.append("pdobj+0x98=%s（→6 表示有 PD）" %
                   (pdobj98 if pdobj98 is not None else "读失败"))
    # ---- 主判（互斥，按序）----
    if dec["magic"] != MAGIC63 or dec["count"] == 0:
        verdict = "REFILL_NOT_RUN"
        label = ("cave_end 未执行（magic/count 无效）：hook_end 未装 / End 未调用 / 未录制")
        reasons.append("v6.3 洞 magic=%#x count=%d（期望 magic=%#x）"
                       % (dec["magic"], dec["count"], MAGIC63))
        if gate_ok is False:
            reasons.append("hook_end live 非本包 b ⇒ 先确认 staging/ARM/DONE")
    else:
        gs = [g for g in dec["groups"] if g["used"]]
        gate_open = [g for g in gs if g["gate_before"] != 0]
        refilled = [g for g in gs if g["gate_after"] != 0 and (g["flags"] & 1)]
        anomaly = [g for g in gs if (g["flags"] & 1) and g["gate_after"] == 0]
        reasons.append("v6.3 End cave count=%d 覆盖槽=%s fill_count=%d msg(全局槽)=%#x"
                       % (dec["count"], dec["used"], dec["fill_count"], dec["msg"]))
        for g in gs:
            why = ("已存在(skip)" if g["gate_before"] != 0 else
                   ("memcpy 重填" if (g["flags"] & 1) else "未重填"))
            reasons.append("槽%-2d rec=%#x before=%#x after=%#x flags=%#x msg_used=%#x [%s]"
                           % (g["i"], g["rec"], g["gate_before"], g["gate_after"],
                              g["flags"], g["msg_used"], why))
        if anomaly:
            reasons.append("异常：flags bit0=1 但 gate_after=0（memcpy 执行但门仍 0）")
        if gate_open:
            verdict = "END_GATE_OPEN"
            label = "End 时 gate_before 已非 0 ⇒ 描述符本轮存活到 End（无需重填；param+0x90 非 NULL）"
        elif refilled:
            verdict = "REFILL_RAN"
            label = "End 前重填生效（gate_after 非 0）⇒ End 输出非 NULL param+0x90"
        elif anomaly:
            verdict = "REFILL_NOT_RUN"
            label = "memcpy 执行过但 gate_after 仍 0（异常：描述符未生效）"
        else:
            verdict = "REFILL_NOT_RUN"
            label = "cave_end 跑过但无任何重填（门未打开/msg 无效/守卫拦截）"
            sub = []
            if dec["fill_count"] == 0:
                sub.append("fill_count=0 ⇒ fill cave 未跑（hook_fill/触发）")
            if all(g["msg_used"] == 0 for g in gs):
                sub.append("msg_used 全 0 ⇒ fill 未写 msg 槽")
            if all(g["rec"] == 0 for g in gs):
                sub.append("x24(record) 全 0 ⇒ End 现场 record 无效")
            if sub:
                reasons.append("子因：" + "；".join(sub))
    # ---- v6.x 复用洞计数（增量）----
    counters = dict(base_counts or {})
    deltas = {}
    for k in ("h2", "h5", "h6old"):
        d = (base_counts or {}).get(k) or {}
        cur = (live.get("v6x") or {}).get(k)
        if cur and d and d.get("count") is not None:
            deltas[k] = cur["count"] - d["count"]
        elif cur:
            deltas[k] = None
    return dict(verdict=verdict, label=label, reasons=reasons, flags=flags,
                event_on=event_on, pd_ring_valid=ring_valid, pd_data=pd_data,
                counters=dict(live.get("v6x") or {}), deltas=deltas)


# ================================================================ 自测
def _mk63(entries, count=None, fill_count=None, msg=0):
    raw = bytearray(D63["end"] - D63["begin"])
    b = D63["begin"]

    def p32(off, v):
        struct.pack_into("<I", raw, off - b, v & 0xFFFFFFFF)

    def p64(off, v):
        struct.pack_into("<Q", raw, off - b, v & 0xFFFFFFFFFFFFFFFF)
    n = len(entries) if count is None else count
    p32(D63["magic"], MAGIC63)
    p32(D63["count"], n)
    p32(D63["idx"], n & IDX_MASK)
    p32(D63["fill_count"], fill_count if fill_count is not None else 1)
    p64(D63["msg"], msg)
    for k in range(1, n + 1):
        st = k & IDX_MASK
        e = entries[k - 1]
        p32(D63["flags"] + 4 * st, e.get("flags", 0))
        p64(D63["rec"] + 8 * st, e.get("rec", 0))
        p32(D63["gate_before"] + 4 * st, e.get("gate_before", 0))
        p32(D63["gate_after"] + 4 * st, e.get("gate_after", 0))
        p64(D63["msg_used"] + 8 * st, e.get("msg_used", 0))
    return bytes(raw)


def self_test():
    print("=== read_v63 self-test（离线，不连相机）===")
    ok = fail = 0

    def ck(name, cond):
        nonlocal ok, fail
        if cond:
            ok += 1
            print("  [PASS]", name)
        else:
            fail += 1
            print("  [FAIL]", name)

    MSG = 0x1_16EA62D8
    REC = 0x1_17B74398
    live0 = dict(a6654=0, a6658=0, pdobj_98=0, ctx_key=None,
                 ring=dict(idx=0, slots=[]), v6x={})
    # 1 未执行
    d = decode63(_mk63([], count=0))
    j = judge(d, live0)
    ck("1 cave_end 未执行 ⇒ REFILL_NOT_RUN", j["verdict"] == "REFILL_NOT_RUN")
    ck("2 无事件 ⇒ EVENT_ON=False", j["flags"]["EVENT_ON"] is False)
    # 3 重填成功
    raw = _mk63([dict(rec=REC, flags=1, gate_before=0, gate_after=0x20450291,
                      msg_used=MSG)], msg=MSG, fill_count=5)
    d = decode63(raw)
    ck("3 洞解码 magic/count/idx/fill_count",
       d["magic"] == 0xC9C9 and d["count"] == 1 and d["idx"] == 1 and d["fill_count"] == 5)
    ck("4 槽1 字段解码（flags/rec/gate×2/msg）",
       d["groups"][1]["flags"] == 1 and d["groups"][1]["rec"] == REC
       and d["groups"][1]["gate_after"] == 0x20450291
       and d["groups"][1]["msg_used"] == MSG)
    j = judge(d, live0)
    ck("5 重填生效 ⇒ REFILL_RAN", j["verdict"] == "REFILL_RAN")
    ck("6 used 槽 = [1]", d["used"] == [1])
    # 7 END_GATE_OPEN 优先于 REFILL_RAN
    raw = _mk63([dict(rec=REC, flags=1, gate_before=0x247102,
                      gate_after=0x247102, msg_used=MSG)], msg=MSG)
    j = judge(decode63(raw), live0)
    ck("7 gate_before 非 0 ⇒ END_GATE_OPEN（优先）", j["verdict"] == "END_GATE_OPEN")
    # 8 flags bit0 但 gate_after=0：仍算 REFILL_NOT_RUN + 异常 reason
    raw = _mk63([dict(rec=REC, flags=1, gate_before=0, gate_after=0,
                      msg_used=MSG)], msg=MSG)
    j = judge(decode63(raw), live0)
    ck("8 memcpy 执行但门仍 0 ⇒ REFILL_NOT_RUN + 异常",
       j["verdict"] == "REFILL_NOT_RUN"
       and any("异常" in r for r in j["reasons"]))
    # 9 fill 未跑子因
    raw = _mk63([dict(rec=REC, msg_used=0)], msg=0, fill_count=0)
    j = judge(decode63(raw), live0)
    ck("9 fill_count=0 且 msg=0 ⇒ REFILL_NOT_RUN + fill 子因",
       j["verdict"] == "REFILL_NOT_RUN"
       and any("fill_count=0" in r for r in j["reasons"]))
    # 10 EVENT_ON bit1
    j = judge(decode63(_mk63([dict(rec=REC, flags=1, gate_after=1, msg_used=MSG)],
                             msg=MSG)), dict(live0, a6658=0x2))
    ck("10 A6658 bit1=1 ⇒ EVENT_ON", j["flags"]["EVENT_ON"] is True)
    # 11 A6654 非 0 也 EVENT_ON
    j = judge(decode63(_mk63([], count=0)), dict(live0, a6654=0x100))
    ck("11 A6654 非 0 ⇒ EVENT_ON", j["flags"]["EVENT_ON"] is True)
    # 12 PD_RING_VALID / PD_DATA
    slots = [dict(i=0, valid=0, key=0x3EF), dict(i=1, valid=1, key=0x416),
             dict(i=2, valid=0, key=0), dict(i=3, valid=0, key=0)]
    j = judge(decode63(_mk63([], count=0)),
              dict(live0, ctx_key=0x416, ring=dict(idx=1, slots=slots)))
    ck("12 环槽 valid=1 且 key==ctx+0x6C ⇒ PD_RING_VALID+PD_DATA",
       j["flags"]["PD_RING_VALID"] is True and j["flags"]["PD_DATA"] is True)
    # 13 valid=1 但 key 不匹配 ⇒ 不算 PD_DATA
    j = judge(decode63(_mk63([], count=0)),
              dict(live0, ctx_key=0x999, ring=dict(idx=1, slots=slots)))
    ck("13 valid=1 但 key 不匹配 ⇒ PD_DATA=False",
       j["flags"]["PD_RING_VALID"] is True and j["flags"]["PD_DATA"] is False)
    # 14 槽 stride / PA 计算
    ck("14 slot PA = base + i*0x96B8",
       ring_slot_pa(0x4_0FD61E18, 0) == 0x4_0FD61E18
       and ring_slot_pa(0x4_0FD61E18, 2) == 0x4_0FD61E18 + 2 * 0x96B8)
    # 15 地址常量与 json 一致（deep_ring_format §6）
    ck("15 常量：idx 0x4_15C8898C / base 0x4_0FD61E18 / pdobj+0x98",
       RING_IDX == 0x4_15C8898C and RING_BASE == 0x4_0FD61E18
       and PDOBJ + 0x98 == 0x4_15C893D8 + 0x98)
    ck("16 常量：A6654/A6658 PA", EVT_A6654 == 0x4_160B6654
       and EVT_A6658 == EVT_A6654 + 4)
    # 17 v6.x 洞解码
    rawv = bytearray(V6X["h2"]["end"] - V6X["h2"]["begin"])
    struct.pack_into("<III", rawv, 0, 0xD2D2, 2520, 0)
    h2 = decode_v6x(bytes(rawv), V6X["h2"])
    ck("17 H2 洞 magic/count 解码（ran=True）", h2["ran"] and h2["count"] == 2520)
    # 18 计数增量
    base = dict(h2=dict(count=2000), h5=dict(count=6000), h6old=dict(count=107347))
    j = judge(decode63(_mk63([], count=0)), dict(live0, v6x=dict(h2=dict(count=2520),
              h5=dict(count=6650), h6old=dict(count=107347))), base_counts=base)
    ck("18 增量：H2 +520 / H5 +650 / H6旧 +0",
       j["deltas"]["h2"] == 520 and j["deltas"]["h5"] == 650
       and j["deltas"]["h6old"] == 0)
    # 19 轮转 used_slots：count=9 ⇒ 槽 [0..7]
    ck("19 used_slots(9) 覆盖全部 8 槽", sorted({st for _, st in used_slots(9)}) == list(range(8)))
    # 20 多槽 count=3 ⇒ 槽 1,2,3
    ck("20 used_slots(3)=[1,2,3]", [st for _, st in used_slots(3)] == [1, 2, 3])
    # 21 gate live 门禁：hook_end 三种允许值
    ck("21 hook_end live 允许集合 = {stock 098d83d2, v6.1 5e08cb17, 本包 2a07cb17}",
       HOOK_END_STOCK.hex() == "098d83d2" and HOOK_END_PREV.hex() == "5e08cb17"
       and HOOK_END_NEW.hex() == "2a07cb17")
    ck("22 hook_fill live 允许集合 = {stock 78021214, 本包 74dadc17}",
       HOOK_FILL_STOCK.hex() == "78021214" and HOOK_FILL_NEW.hex() == "74dadc17")
    ck("23 E1/E2 原字与 json 一致（E1 cbz / E2 mov w2,#1）",
       E1["stock"] == "60260034" and E2["stock"] == "22144038")
    print("=== 结果：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


# ================================================================ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="", help="另存 read_v63_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    ap.add_argument("--baseline", default="", help="对比基线 read_v63_*.json（算 H2/H5 增量）")
    ap.add_argument("--no-live-pd", action="store_true", help="跳过 PD 数据面 live 回读")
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

    # 基线（用于计数增量）
    base_counts, base_name = {}, ""
    bpath = None
    if a.baseline:
        bpath = Path(a.baseline)
    elif a.label and (HERE / ("read_v63_%s.json" % a.label)).exists():
        bpath = HERE / ("read_v63_%s.json" % a.label)
    if bpath and bpath.exists():
        bj = json.loads(bpath.read_text())
        base_counts = (bj.get("fields", {}).get("v6x") or {})
        base_name = str(bpath.name)

    payload = (M7 / "m7_payload.bin").read_bytes() if (M7 / "m7_payload.bin").exists() else b""
    snap = dict(label=a.label, baseline=base_name)
    cam = el3warm.Cam(cap48=4000)
    cam.pace = 0.01
    try:
        print("=== live 门禁（v6.3：cave_fill/hook_fill/cave_end/hook_end + E1/E2）===")
        gate = {}
        lv = rd(cam, FILL_PA, len(FILL), "cave_fill")
        gate["cave_fill"] = lv == FILL
        print("  cave_fill %#011x len %d: %s" % (FILL_PA, len(FILL),
              "OK" if gate["cave_fill"] else "!! 非本包"))
        lv = rd(cam, HOOK_FILL_PA, 4, "hook_fill")
        gate["hook_fill"] = lv == HOOK_FILL_NEW
        print("  hook_fill %#011x file 0x8CB1B0: %s %s" % (HOOK_FILL_PA, lv.hex(),
              "OK(本包 b → cave_fill)" if gate["hook_fill"] else
              ("stock（未装）" if lv == HOOK_FILL_STOCK else "!! 未知值")))
        lv = rd(cam, END_PA, len(END), "cave_end")
        gate["cave_end"] = lv == END
        print("  cave_end  %#011x len %d: %s" % (END_PA, len(END),
              "OK" if gate["cave_end"] else "!! 非本包"))
        lv = rd(cam, HOOK_END_PA, 4, "hook_end")
        gate["hook_end"] = lv == HOOK_END_NEW
        gate["hook_end_prev"] = lv == HOOK_END_PREV
        gate["hook_end_v55"] = lv == HOOK_END_V55
        print("  hook_end  %#011x file 0xD40758: %s %s" % (HOOK_END_PA, lv.hex(),
              "OK(本包 b → cave_end)" if gate["hook_end"] else
              ("stock（未装）" if lv == HOOK_END_STOCK else
               ("v6.1 H6 旧 b（未换成本包）" if gate["hook_end_prev"] else
                ("v5.5 旧 b（未换成本包）" if gate["hook_end_v55"] else "!! 未知值")))))
        for nm, spec in (("E1", E1), ("E2", E2)):
            v = rd(cam, APP_PA + spec["file"], 4, nm)
            gate[nm.lower()] = v.hex() in (spec["stock"], spec["new"])
            print("  %s     0x%06X: %s %s" % (nm, spec["file"], v.hex(),
                  spec["new"] if v.hex() == spec["new"] else
                  ("stock" if v.hex() == spec["stock"] else "!! 未知")))
        # h1v3 五段（只读核对；payload 缺失时跳过不算 FAIL）
        if payload:
            sdm = rd(cam, APP_PA + SDM10["file"], SDM10["len"], "SDM10")
            sdm_ok = sdm == payload[0:SDM10["len"]]
            four_ok = True
            for seg in H1V3_FOUR:
                want = payload[seg["payload_off"]:seg["payload_off"] + seg["len"]]
                four_ok &= rd(cam, APP_PA + seg["file"], seg["len"], seg["name"]) == want
            gate["h1v3"] = sdm_ok and four_ok
            print("  h1v3   SDM10 192B: %s（+0x8E=%#x）；四段 %s"
                  % ("OK" if sdm_ok else "!!", sdm[0x8E], "ALL OK" if four_ok else "FAIL"))
        else:
            gate["h1v3"] = None
            print("  h1v3   （%s 缺失，跳过只读核对）" % (M7 / "m7_payload.bin"))
        gate["all"] = all(gate[k] for k in ("cave_fill", "hook_fill", "cave_end",
                                            "hook_end", "e1", "e2"))
        print("  门禁 => %s" % ("ALL PASS" if gate["all"] else
                                "部分 FAIL（洞数据仍可读，结论要打折）"))

        # ---------------- 0xF00 洞（v6.3 End 重填采样） ----------------
        raw = rd(cam, HOLE_PA + D63["begin"], D63["end"] - D63["begin"], "hole63")
        if a.raw:
            print("\nraw hole v6.3 %#x..%#x: %s" % (D63["begin"], D63["end"], raw.hex()))
        dec = decode63(raw)
        print("\n=== v6.3 End 重填洞（PA %#x + %#x..%#x）===" % (HOLE_PA, D63["begin"], D63["end"]))
        print("  magic=%#x count=%d 覆盖槽=%s fill_count=%d msg(全局槽)=%#x  %s"
              % (dec["magic"], dec["count"], dec["used"], dec["fill_count"], dec["msg"],
                 "（End cave 已执行）" if dec["magic"] == MAGIC63 else "（未执行）"))
        gs_ = [g for g in dec["groups"] if g["used"]]
        print("  分布：refill 执行(flags bit0) %d/%d ；gate_before!=0 %d/%d ；gate_after!=0 %d/%d"
              % (sum(1 for g in gs_ if g["flags"] & 1), len(gs_),
                 sum(1 for g in gs_ if g["gate_before"] != 0), len(gs_),
                 sum(1 for g in gs_ if g["gate_after"] != 0), len(gs_)))
        print("  %-3s %-6s %-18s %-11s %-11s %-6s %-18s"
              % ("槽", "flags", "x24(record)", "gate_before", "gate_after", "重填", "msg_used"))
        for g in dec["groups"]:
            if not g["used"] and not any((g["flags"], g["rec"], g["gate_before"],
                                          g["gate_after"], g["msg_used"])):
                continue
            print("  %-3d %-6#x %-18#x %-11#x %-11#x %-6s %-18#x"
                  % (g["i"], g["flags"], g["rec"], g["gate_before"], g["gate_after"],
                     "YES" if (g["flags"] & 1) else ("已在" if g["gate_before"] else "no"),
                     g["msg_used"]))

        # ---------------- v6.x 复用洞（H2/H5 计数增量 + H6 旧洞） ----------------
        v6x = {}
        for k in ("h2", "h5", "h6old"):
            spec = V6X[k]
            r = rd(cam, HOLE_PA + spec["begin"], spec["end"] - spec["begin"], spec["name"])
            if a.raw:
                print("\nraw hole %s %#x..%#x: %s" % (spec["name"], spec["begin"], spec["end"], r.hex()))
            v6x[k] = decode_v6x(r, spec)
        print("\n=== v6.x 复用洞（本包不写；H2/H5 由 v6.0/v6.1 hook 写，H6 旧洞本 boot 不再更新）===")
        for k in ("h2", "h5", "h6old"):
            d = v6x[k]
            dlt = live_delta(d, base_counts.get(k))
            print("  %-6s %-22s magic=%#x count=%-6d 槽=%s %s"
                  % (k, d["name"], d["magic"], d["count"], d["slots"][:8],
                     ("（增量 %s）" % dlt) if dlt is not None else ""))
        if v6x["h6old"]["ran"]:
            print("  注：H6 旧洞 count=%d 是 v6.1 时代残留；本 boot 该 hook 已被本包替换，计数不再增长"
                  % v6x["h6old"]["count"])

        # ---------------- PD 数据面 live 回读 ----------------
        live = dict(v6x=v6x)
        if not a.no_live_pd:
            def tryrd(pa, n, tag):
                try:
                    return rd(cam, pa, n, tag, tries=2)
                except SystemExit:
                    return None
            b = tryrd(EVT_A6654, 4, "A6654")
            live["a6654"] = struct.unpack("<I", b)[0] if b else None
            b = tryrd(EVT_A6658, 4, "A6658")
            live["a6658"] = struct.unpack("<I", b)[0] if b else None
            b = tryrd(PDOBJ + 0x98, 4, "pdobj+0x98")
            live["pdobj_98"] = struct.unpack("<I", b)[0] if b else None
            b = tryrd(PDOBJ + 0xC0, 8, "pdobj+0xC0")
            live["pdobj_c0"] = struct.unpack("<Q", b)[0] if b else None
            b = tryrd(CTX + 0x6C, 4, "ctx+0x6C")
            live["ctx_key"] = struct.unpack("<I", b)[0] if b else None
            b = tryrd(CTX + 8, 4, "ctx+8")
            live["ctx_p8"] = struct.unpack("<I", b)[0] if b else None
            b = tryrd(DEDUPE, 4, "dedupe")
            live["dedupe"] = struct.unpack("<I", b)[0] if b else None
            # 环基址：优先读静态指针槽（[0x1_1CDB3EC8]），fail 用静态常量
            b = tryrd(RING_BASE_PTR, 8, "ring_base_ptr")
            ring_base = RING_BASE
            if b:
                cand = struct.unpack("<Q", b)[0]
                if 0x1_00000000 <= cand < 0x1_20000000 and (cand & 0xF) == 0x8:
                    ring_base = cand
            b = tryrd(RING_IDX, 1, "ring_idx")
            idx = b[0] if b else None
            slots = []
            for i in range(4):
                sp = ring_slot_pa(ring_base, i)
                vb = tryrd(sp, 1, "slot%d valid" % i)
                kb = tryrd(sp + 4, 4, "slot%d key" % i)
                sb = tryrd(sp + 1, 1, "slot%d seq" % i)
                slots.append(dict(i=i, pa=sp,
                                  valid=(vb[0] if vb else None),
                                  seq=(sb[0] if sb else None),
                                  key=(struct.unpack("<I", kb)[0] if kb else None)))
            live["ring"] = dict(base=ring_base, idx=idx, slots=slots)
            print("\n=== PD 数据面（live 只读；deep_ring_format ◆）===")
            print("  A6654=%s A6658=%s（bit1=%s）"
                  % (hex(live["a6654"]) if live["a6654"] is not None else "读失败",
                     hex(live["a6658"]) if live["a6658"] is not None else "读失败",
                     ((live["a6658"] >> 1) & 1) if live["a6658"] is not None else "?"))
            print("  pdobj+0x98=%s pdobj+0xC0=%s ctx+0x6C=%s ctx+8=%s dedupe=%s"
                  % (live["pdobj_98"], hex(live["pdobj_c0"]) if live["pdobj_c0"] is not None else "读失败",
                     hex(live["ctx_key"]) if live["ctx_key"] is not None else "读失败",
                     live["ctx_p8"],
                     hex(live["dedupe"]) if live["dedupe"] is not None else "读失败"))
            print("  PD 环 base=%#x idx(u8)=%s" % (ring_base, idx))
            for s in slots:
                print("    槽%d PA=%#x valid=%s seq=%s key=%s"
                      % (s["i"], s["pa"], s["valid"], s["seq"],
                         hex(s["key"]) if s["key"] is not None else "读失败"))

        # ---------------- 自动判读 ----------------
        j = judge(dec, live, gate_ok=gate["hook_end"], base_counts=base_counts)
        print("\n=== ★ 自动判读 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  => 【%s】%s" % (j["verdict"], j["label"]))
        for code in ("EVENT_ON", "PD_RING_VALID", "PD_DATA"):
            print("  %-13s = %s" % (code, j["flags"].get(code)))
        print("  判读码：REFILL_NOT_RUN / REFILL_RAN / END_GATE_OPEN / EVENT_ON / PD_RING_VALID")
        print("  判据链：%s → EVENT_ON=%s → PD_RING_VALID=%s/PD_DATA=%s"
              % (j["verdict"], j["flags"]["EVENT_ON"], j["flags"]["PD_RING_VALID"],
                 j["flags"]["PD_DATA"]))
        snap["fields"] = dict(v63=dec, gate=gate, live={k: v for k, v in live.items()
                                                        if k != "v6x"}, v6x=v6x)
        snap["derived"] = dict(judge=j, gate=gate)
    finally:
        try:
            cam.close()
        except Exception:
            pass

    if a.label:
        out = HERE / ("read_v63_%s.json" % a.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False, default=str))
        print("\n已保存 %s" % out)
    return 0


def live_delta(cur, base):
    if not base or base.get("count") is None:
        return None
    return cur["count"] - base["count"]


if __name__ == "__main__":
    raise SystemExit(main())

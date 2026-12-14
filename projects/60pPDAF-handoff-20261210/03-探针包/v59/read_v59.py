#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v59.py -- v5.9「End 前重填 PAS 描述符」判读：live 门禁 + 三洞解码 + 自动判读

用法（仓库根执行；服务模式 2370，录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v59/read_v59.py
  .venv-mac/bin/python work/s9port/probe/v59/read_v59.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v59/read_v59.py --self-test     # 离线自测（不连相机）

live 门禁（全部只读）：
  cave_fill  file 0x1B80 PA 0x4_1CA37B80 len 36   == cave_fill.bin
  cave_end   file 0x2400 PA 0x4_1CA38400 len 332  == cave_end.bin
  hook_end   file 0xD40758 PA 0x4_1D776758        ∈ {stock 098d83d2, v5.5 b ce05cb17, 本包 b 2a07cb17}
  fill hook  file 0x8CB1B0 PA 0x4_1D3011B0        ∈ {stock 78021214, v5.6 b 74dadc17}（依赖门）
  h1v3       SDM10 192B(+0x8E=1) + map/TG/VdOut/T0 四段（只读核对）
  E1         file 0x89F834 PA 0x4_1D2D5834        ∈ {stock 60260034, NOP 1f2003d5}
  E2         file 0x89BFF0 PA 0x4_1D2D1FF0        ∈ {stock 22144038, mov w2,#1 22008052}

洞解码（PA 0x4_1A000000）：
  v5.9 0xF00..0x1000（本包 End 重填）：
    0xF00 msg(u64, fill cave 写) / 0xF14 fill_count；
    0xF08 magic=0xC9C9 / 0xF0C count / 0xF10 idx（End cave 写）；
    0xF20+idx*4 flags(bit0=执行 memcpy) / 0xF40+idx*8 x24(record) /
    0xF80+idx*4 gate_before=u32[rec+0x1C6C] / 0xFA0+idx*4 gate_after /
    0xFC0+idx*8 msg_used。
  v5.5 0x300..0x440（历史 End 探针，本 boot 不再执行；DRAM 掉电保留，可作历史对照）：
    1C6C×8 @0x3A0+idx*4、C98×8 @0x3C0+idx*4、event A6658×8 @0x420+idx*4。
  v5.4 0x100..0x260（Begin 探针，本 boot 仍执行）：
    magic=0xB8B8 / count / LR @0x140 / plan @0x180 / C98/CA4/plan+0x10/plan+0 /
    event A6658 @0x240+idx*4（bit1 = J1）。

自动判读（主判 + EVENT_ON 标志）：
  HOOK_NOT_RUN    : v5.9 magic/count 无效 ⇒ End cave 未执行（hook 未装/End 未调用/未录制）
  FILL_NOT_RUN    : End cave 跑过，但 msg 槽全 0 / fill_count=0 ⇒ fill cave 未跑（v5.6 hook 缺失?）
  REFILL_RAN      : 任一有效样本 gate_after != 0，或 gate_before!=0（描述符已在）
                    ⇒ End 侧 record+0x1C6C 非 0（★ 决定性：End 会输出 param+0x90）
  REFILL_NOT_RUN  : End cave 跑过、msg 有效、但无任何样本重填（看子因：MSG4_ZERO/REC_INVALID）
  REFILL_ANOMALY  : flags bit0=1 但 gate_after=0（memcpy 执行但门仍 0，异常）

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
META = json.loads((HERE / "build_v59.json").read_text())
FILL = (HERE / "cave_fill.bin").read_bytes()
END = (HERE / "cave_end.bin").read_bytes()

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
c = META["caves"]
FILL_PA = int(c["fill"]["pa"], 16)
END_PA = int(c["end"]["pa"], 16)
HOOK_END_PA = int(META["hooks"]["end"]["site_pa"], 16)
FILL_HOOK_PA = int(META["hooks"]["fill"]["site_pa"], 16)
HOOK_END_STOCK = bytes.fromhex(META["hooks"]["end"]["orig_le"])
HOOK_END_PREV = bytes.fromhex(META["hooks"]["end"]["prev_live_le"])
HOOK_END_NEW = bytes.fromhex(META["hooks"]["end"]["new_le"])
FILL_HOOK_STOCK = bytes.fromhex(META["hooks"]["fill"]["stock_le"])
FILL_HOOK_PREV = bytes.fromhex(META["hooks"]["fill"]["prev_live_le"])
HOLE_PA = int(META["hole"]["pa"], 16)

# 前序包只读门禁
M7 = ROOT / "work" / "mode7"
SDM10 = dict(file=0x20C3F60, len=192)
H1V3_FOUR = [
    dict(name="map[10]", file=0x20BADD2, len=1, payload_off=192),
    dict(name="TG(10,5994)", file=0x20BDB4C, len=4, payload_off=193),
    dict(name="VdOut[10]", file=0x20BB438, len=44, payload_off=197),
    dict(name="T0[46]", file=0x209E8C8, len=4, payload_off=241),
]
E1 = dict(file=0x89F834, stock="60260034", new="1f2003d5", name="E1 cbz->NOP")
E2 = dict(file=0x89BFF0, stock="22144038", new="22008052", name="E2 mov w2,#1")
EVENT = dict(va=0x1_160B6658, pa=0x4_160B6658)

# 洞字段
D59 = dict(begin=0xF00, end=0x1000, msg=0xF00, magic=0xF08, count=0xF0C, idx=0xF10,
           fill_count=0xF14, flags=0xF20, rec=0xF40, gate_before=0xF80,
           gate_after=0xFA0, msg_used=0xFC0)
D55 = dict(begin=0x300, end=0x440, magic=0x300, count=0x304, rec=0x340, f1C68=0x380,
           f1C6C=0x3A0, fC98=0x3C0, fCA4=0x3E0, f22B0=0x400, event=0x420)
D54 = dict(begin=0x100, end=0x260, magic=0x100, count=0x104, lr=0x140, plan=0x180,
           c98=0x1C0, ca4=0x1E0, p10=0x200, p0=0x220, event=0x240)
MAGIC59 = 0xC9C9
MAGIC55 = 0xB9B9
MAGIC54 = 0xB8B8
IDX_MASK = 7


# ================================================================ 解码
def _g4(raw, off, base):
    return struct.unpack_from("<I", raw, off - base)[0]


def _g8(raw, off, base):
    return struct.unpack_from("<Q", raw, off - base)[0]


def used_slots(count):
    """count 次执行（每次先 ++ 再 idx=count&7）覆盖的槽。"""
    if count <= 0:
        return []
    if count >= 8:
        return list(range(8))
    return sorted({k & IDX_MASK for k in range(1, count + 1)})


def decode59(raw):
    b = D59["begin"]
    d = dict(magic=_g4(raw, D59["magic"], b), count=_g4(raw, D59["count"], b),
             idx=_g4(raw, D59["idx"], b), fill_count=_g4(raw, D59["fill_count"], b),
             msg=_g8(raw, D59["msg"], b), groups=[], used=[])
    d["used"] = used_slots(d["count"])
    for i in range(8):
        d["groups"].append(dict(
            i=i, used=i in d["used"],
            flags=_g4(raw, D59["flags"] + 4 * i, b),
            rec=_g8(raw, D59["rec"] + 8 * i, b),
            gate_before=_g4(raw, D59["gate_before"] + 4 * i, b),
            gate_after=_g4(raw, D59["gate_after"] + 4 * i, b),
            msg_used=_g8(raw, D59["msg_used"] + 8 * i, b)))
    return d


def decode55(raw):
    b = D55["begin"]
    d = dict(magic=_g4(raw, D55["magic"], b), count=_g4(raw, D55["count"], b),
             used=used_slots(_g4(raw, D55["count"], b)), groups=[])
    for i in range(8):
        d["groups"].append(dict(
            i=i, used=i in d["used"],
            rec=_g8(raw, D55["rec"] + 8 * i, b),
            f1C68=_g4(raw, D55["f1C68"] + 4 * i, b),
            f1C6C=_g4(raw, D55["f1C6C"] + 4 * i, b),
            fC98=_g4(raw, D55["fC98"] + 4 * i, b),
            fCA4=_g4(raw, D55["fCA4"] + 4 * i, b),
            f22B0=_g4(raw, D55["f22B0"] + 4 * i, b),
            ev=_g4(raw, D55["event"] + 4 * i, b)))
    return d


def decode54(raw):
    b = D54["begin"]
    d = dict(magic=_g4(raw, D54["magic"], b), count=_g4(raw, D54["count"], b),
             used=used_slots(_g4(raw, D54["count"], b)), groups=[])
    for i in range(8):
        d["groups"].append(dict(
            i=i, used=i in d["used"],
            lr=_g8(raw, D54["lr"] + 8 * i, b),
            plan=_g8(raw, D54["plan"] + 8 * i, b),
            c98=_g4(raw, D54["c98"] + 4 * i, b),
            ca4=_g4(raw, D54["ca4"] + 4 * i, b),
            p10=_g4(raw, D54["p10"] + 4 * i, b),
            p0=_g4(raw, D54["p0"] + 4 * i, b),
            ev=_g4(raw, D54["event"] + 4 * i, b)))
    return d


# ================================================================ 判读
def judge(d59, d55=None, d54=None, live_msg4=None, hook_ok=None):
    """返回 {verdict,label,reasons,event_on,refill_ran}。live_msg4 为直接读到的 u32[msg+4]"""
    reasons, event_on = [], False
    # EVENT_ON：优先 v5.4 Begin 洞（本 boot 仍执行），无样本退 live 事件字
    if d54:
        evs = [g["ev"] for g in d54["groups"] if g["used"]]
        event_on = any((ev >> 1) & 1 for ev in evs) if evs else bool(
            d54.get("live_event") and ((d54["live_event"] >> 1) & 1))
        if evs:
            reasons.append("v5.4 Begin 洞 event A6658 bit1=%s（样本 %s）"
                           % (event_on, [hex(e) for e in evs]))
    # 主判
    verdict, label = None, ""
    if d59["magic"] != MAGIC59 or d59["count"] == 0:
        verdict = "HOOK_NOT_RUN"
        label = "End cave 未执行（magic/count 无效）：hook_end 未装 / End 未调用 / 未录制"
        reasons.append("v5.9 洞 magic=%#x count=%d（期望 magic=%#x）"
                       % (d59["magic"], d59["count"], MAGIC59))
        if hook_ok is False:
            reasons.append("hook_end live 非本包 b ⇒ 先确认 staging/ARM/DONE")
    else:
        reasons.append("v5.9 End cave count=%d，覆盖槽 %s" % (d59["count"], d59["used"]))
        gs = [g for g in d59["groups"] if g["used"]]
        ran = [g for g in gs if g["gate_before"] != 0 or g["gate_after"] != 0]
        memcpy_ran = [g for g in gs if g["flags"] & 1]
        anomaly = [g for g in memcpy_ran if g["gate_after"] == 0]
        if anomaly:
            verdict = "REFILL_ANOMALY"
            label = "memcpy 执行但 gate_after 仍 0（描述符未生效，异常）"
            reasons.append("异常样本：%s" % [(g["i"], hex(g["msg_used"])) for g in anomaly])
        elif ran:
            verdict = "REFILL_RAN"
            label = "End 侧 record+0x1C6C 非 0 ⇒ 描述符已就绪/已重填（param+0x90 将非 NULL）"
            for g in ran:
                why = "已存在(skip)" if (g["gate_before"] != 0) else \
                      ("memcpy 重填" if (g["flags"] & 1) else "?")
                reasons.append("槽%d: before=%#x after=%#x flags=%#x rec=%#x  msg=%#x  [%s]"
                               % (g["i"], g["gate_before"], g["gate_after"], g["flags"],
                                  g["rec"], g["msg_used"], why))
        elif all(g["msg_used"] == 0 for g in gs) or d59["fill_count"] == 0:
            verdict = "FILL_NOT_RUN"
            label = "msg 槽空 / fill_count=0 ⇒ fill cave 未跑（v5.6 fill hook 缺失或 fill 未触发）"
            reasons.append("msg(全局槽)=%#x fill_count=%d；样本 msg_used=%s"
                           % (d59["msg"], d59["fill_count"],
                              [hex(g["msg_used"]) for g in gs]))
        else:
            verdict = "REFILL_NOT_RUN"
            label = "End cave 跑过、msg 有效，但无样本重填（门未打开）"
            sub = []
            if live_msg4 == 0:
                sub.append("msg+4==0（消息类型不符，与写者 0xD4BBE4 门同因）")
            elif live_msg4 is not None:
                sub.append("msg+4=%#x 非 0" % live_msg4)
            if all(g["rec"] == 0 for g in gs):
                sub.append("x24(record) 全 0 ⇒ End 现场 record 无效")
            reasons.append("样本 msg_used=%s gate_before=%s flags=%s"
                           % ([hex(g["msg_used"]) for g in gs],
                              [hex(g["gate_before"]) for g in gs],
                              [hex(g["flags"]) for g in gs]))
            if sub:
                reasons.append("子因：" + "；".join(sub))
        # v5.5 历史洞对照（本 boot 不再执行）
        if d55 and d55["magic"] == MAGIC55 and d55["count"] > 0:
            reasons.append("v5.5 历史洞仍有数据（count=%d，本 boot 已不执行；1C6C=%s）"
                           % (d55["count"], [hex(g["f1C6C"]) for g in d55["groups"] if g["used"]]))
    return dict(verdict=verdict, label=label, reasons=reasons,
                event_on=event_on, refill_ran=(verdict in ("REFILL_RAN",)))


# ================================================================ 自测
def _mk59(entries, count=None, fill_count=None, msg=0):
    raw = bytearray(D59["end"] - D59["begin"])
    b = D59["begin"]

    def p32(off, v):
        struct.pack_into("<I", raw, off - b, v & 0xFFFFFFFF)

    def p64(off, v):
        struct.pack_into("<Q", raw, off - b, v & 0xFFFFFFFFFFFFFFFF)
    p32(D59["magic"], MAGIC59)
    p32(D59["count"], count if count is not None else len(entries))
    p32(D59["idx"], (count if count is not None else len(entries)) & IDX_MASK)
    p32(D59["fill_count"], fill_count if fill_count is not None else 1)
    p64(D59["msg"], msg)
    for k in range(1, (count if count is not None else len(entries)) + 1):
        st = k & IDX_MASK
        e = entries[k - 1]
        p32(D59["flags"] + 4 * st, e.get("flags", 0))
        p64(D59["rec"] + 8 * st, e.get("rec", 0))
        p32(D59["gate_before"] + 4 * st, e.get("gate_before", 0))
        p32(D59["gate_after"] + 4 * st, e.get("gate_after", 0))
        p64(D59["msg_used"] + 8 * st, e.get("msg_used", 0))
    return bytes(raw)


def _mk54(events):
    raw = bytearray(D54["end"] - D54["begin"])
    b = D54["begin"]
    struct.pack_into("<I", raw, D54["magic"] - b, MAGIC54)
    struct.pack_into("<I", raw, D54["count"] - b, len(events))
    for k, ev in enumerate(events):
        st = (k + 1) & IDX_MASK
        struct.pack_into("<I", raw, D54["event"] + 4 * st - b, ev)
    return bytes(raw)


def self_test():
    print("=== read_v59 self-test（离线，不连相机）===")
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
    # 1) 无数据
    d = decode59(_mk59([], count=0))
    j = judge(d, None, None)
    ck("1 HOOK_NOT_RUN（count=0）", j["verdict"] == "HOOK_NOT_RUN")
    # 2) fill 未跑：msg=0、fill_count=0、有样本未重填
    raw = _mk59([dict(rec=0x1_17B74398)], msg=0, fill_count=0)
    j = judge(decode59(raw), None, None)
    ck("2 FILL_NOT_RUN（msg 槽空/fill_count=0）", j["verdict"] == "FILL_NOT_RUN")
    # 3) 重填成功
    raw = _mk59([dict(rec=0x1_17B74398, flags=1, gate_before=0,
                      gate_after=0x20450291, msg_used=MSG)], msg=MSG, fill_count=5)
    j = judge(decode59(raw), None, None)
    ck("3 REFILL_RAN（flags=1/gate_after 非 0）",
       j["verdict"] == "REFILL_RAN" and j["refill_ran"])
    # 4) 描述符已存在（skip）
    raw = _mk59([dict(rec=0x1_17B74398, flags=0, gate_before=0x20450291,
                      gate_after=0, msg_used=MSG)], msg=MSG, fill_count=5)
    j = judge(decode59(raw), None, None)
    ck("4 REFILL_RAN（gate_before 已非 0 ⇒ 门已开）", j["verdict"] == "REFILL_RAN")
    # 5) 未重填 + msg+4==0 子因
    raw = _mk59([dict(rec=0x1_17B74398, flags=0, gate_before=0,
                      gate_after=0, msg_used=MSG)], msg=MSG, fill_count=5)
    j = judge(decode59(raw), None, None, live_msg4=0)
    ck("5 REFILL_NOT_RUN + MSG4_ZERO 子因",
       j["verdict"] == "REFILL_NOT_RUN"
       and any("msg+4==0" in r for r in j["reasons"]))
    # 6) 异常：flags=1 但 gate_after=0
    raw = _mk59([dict(rec=0x1_17B74398, flags=1, gate_before=0,
                      gate_after=0, msg_used=MSG)], msg=MSG, fill_count=5)
    j = judge(decode59(raw), None, None)
    ck("6 REFILL_ANOMALY", j["verdict"] == "REFILL_ANOMALY")
    # 7) EVENT_ON 从 v5.4 Begin 洞
    d54 = decode54(_mk54([0x2, 0x0, 0x6]))
    j = judge(decode59(_mk59([], count=0)), None, d54)
    ck("7 EVENT_ON（A6658 bit1）", j["event_on"] is True)
    # 8) 槽轮转：count=9 ⇒ 8 槽全用；第 9 次写槽 1
    entries = [dict(rec=0x1000 + k, flags=1, gate_after=1, msg_used=MSG) for k in range(9)]
    d = decode59(_mk59(entries, count=9, msg=MSG))
    ck("8 count=9 ⇒ used=8 槽；idx=1", d["used"] == list(range(8)) and d["idx"] == 1)
    # 9) count=3 ⇒ 覆盖槽 1,2,3
    d = decode59(_mk59(entries[:3], count=3, msg=MSG))
    ck("9 count=3 ⇒ used=[1,2,3]", d["used"] == [1, 2, 3])
    # 10) v5.5 历史洞解码
    d55 = decode55(_mk55())
    ck("10 v5.5 历史洞解码（magic/count/1C6C）", d55["magic"] == MAGIC55 and d55["count"] == 2)
    print("\n=== self-test：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


def _mk55():
    raw = bytearray(D55["end"] - D55["begin"])
    b = D55["begin"]
    struct.pack_into("<I", raw, D55["magic"] - b, MAGIC55)
    struct.pack_into("<I", raw, D55["count"] - b, 2)
    for k, v in ((1, 0x1C6C), (2, 0)):
        st = k & IDX_MASK
        struct.pack_into("<Q", raw, D55["rec"] + 8 * st - b, 0x1_17B74398)
        struct.pack_into("<I", raw, D55["f1C6C"] + 4 * st - b, v)
    return bytes(raw)


# ================================================================ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="", help="把结果另存 read_v59_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印三洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    ap.add_argument("--no-live-rec", action="store_true",
                    help="跳过 live 回读样本 record/msg+4（只解码洞）")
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

    payload = (M7 / "m7_payload.bin").read_bytes() if (M7 / "m7_payload.bin").exists() else b""
    snap = dict(label=a.label)
    cam = el3warm.Cam(cap48=4000)
    cam.pace = 0.01
    try:
        print("=== live 门禁（v5.9：cave_fill/cave_end/hook_end + fill hook + h1v3/E1/E2）===")
        gate = {}
        cave_fill_live = rd(cam, FILL_PA, len(FILL), "cave_fill")
        gate["cave_fill"] = cave_fill_live == FILL
        print("  cave_fill %#011x len %d: %s" % (FILL_PA, len(FILL),
              "OK(cave_fill.bin)" if gate["cave_fill"] else "!! 非本包（未装/被覆盖）"))
        cave_end_live = rd(cam, END_PA, len(END), "cave_end")
        gate["cave_end"] = cave_end_live == END
        print("  cave_end  %#011x len %d: %s" % (END_PA, len(END),
              "OK(cave_end.bin)" if gate["cave_end"] else "!! 非本包（未装/被覆盖）"))
        hook_live = rd(cam, HOOK_END_PA, 4, "hook_end")
        gate["hook_end"] = hook_live == HOOK_END_NEW
        gate["hook_end_stock"] = hook_live == HOOK_END_STOCK
        gate["hook_end_prev"] = hook_live == HOOK_END_PREV
        print("  hook_end  %#011x file 0x%06X: %s %s" % (HOOK_END_PA, 0xD40758, hook_live.hex(),
              "OK(本包 b → cave_end)" if gate["hook_end"] else
              ("stock（未装）" if gate["hook_end_stock"] else
               ("v5.5 旧 b（未换成 v5.9）" if gate["hook_end_prev"] else "!! 未知值"))))
        fh = rd(cam, FILL_HOOK_PA, 4, "fill_hook")
        gate["fill_hook"] = fh == FILL_HOOK_PREV
        print("  fill hook %#011x file 0x%06X: %s %s" % (FILL_HOOK_PA, 0x8CB1B0, fh.hex(),
              "OK(v5.6 b → cave_fill)" if gate["fill_hook"] else
              ("stock（v5.6 未装）" if fh == FILL_HOOK_STOCK else "!! 未知值")))
        # h1v3（只读核对）
        sdm = rd(cam, APP_PA + SDM10["file"], SDM10["len"], "SDM10")
        sdm_ok = bool(payload) and sdm == payload[0:SDM10["len"]]
        four_ok = bool(payload)
        for seg in H1V3_FOUR:
            want = payload[seg["payload_off"]:seg["payload_off"] + seg["len"]] if payload else b""
            live = rd(cam, APP_PA + seg["file"], seg["len"], seg["name"])
            four_ok &= bool(want) and live == want
        gate["h1v3"] = sdm_ok and four_ok
        print("  h1v3   SDM10 192B: %s（+0x8E=%#x）；四段 %s"
              % ("OK(==payload)" if sdm_ok else "!! != payload", sdm[0x8E],
                 "ALL OK" if four_ok else "FAIL"))
        e1 = rd(cam, APP_PA + E1["file"], 4, "E1")
        gate["e1"] = e1.hex() in (E1["stock"], E1["new"])
        print("  E1     0x%06X: %s %s" % (E1["file"], e1.hex(),
              "NOP" if e1.hex() == E1["new"] else
              ("stock" if e1.hex() == E1["stock"] else "!! 未知")))
        e2 = rd(cam, APP_PA + E2["file"], 4, "E2")
        gate["e2"] = e2.hex() in (E2["stock"], E2["new"])
        print("  E2     0x%06X: %s %s" % (E2["file"], e2.hex(),
              "mov w2,#1" if e2.hex() == E2["new"] else
              ("stock" if e2.hex() == E2["stock"] else "!! 未知")))
        gate["all"] = all(gate[k] for k in ("cave_fill", "cave_end", "hook_end",
                                            "fill_hook", "h1v3", "e1", "e2"))
        print("  门禁 => %s" % ("ALL PASS" if gate["all"] else
                                "部分 FAIL（洞数据仍可读，结论要打折）"))

        # ---------------- 三洞解码 ----------------
        raw59 = rd(cam, HOLE_PA + D59["begin"], D59["end"] - D59["begin"], "hole59")
        if a.raw:
            print("\nraw hole v5.9 %#x..%#x: %s" % (D59["begin"], D59["end"], raw59.hex()))
        d59 = decode59(raw59)
        print("\n=== v5.9 End 重填洞（PA %#x + %#x..%#x）===" % (HOLE_PA, D59["begin"], D59["end"]))
        print("  magic=%#x count=%d 覆盖槽=%s fill_count=%d msg(全局槽)=%#x  %s"
              % (d59["magic"], d59["count"], d59["used"], d59["fill_count"], d59["msg"],
                 "（End cave 已执行）" if d59["magic"] == MAGIC59 else "（未执行）"))
        print("  %-3s %-6s %-18s %-11s %-11s %-6s %-18s"
              % ("槽", "flags", "x24(record)", "gate_before", "gate_after", "重填", "msg_used"))
        for g in d59["groups"]:
            if not g["used"] and not any((g["flags"], g["rec"], g["gate_before"],
                                          g["gate_after"], g["msg_used"])):
                continue
            print("  %-3d %-6#x %-18#x %-11#x %-11#x %-6s %-18#x"
                  % (g["i"], g["flags"], g["rec"], g["gate_before"], g["gate_after"],
                     "YES" if g["flags"] & 1 else "no", g["msg_used"]))
        unused = [g["i"] for g in d59["groups"] if not g["used"]
                  and not any((g["flags"], g["rec"], g["gate_before"], g["gate_after"],
                               g["msg_used"]))]
        if unused:
            print("  未覆盖槽：%s（count<8 正常；第 k 次写组 k&7，首次写组 1）" % (unused,))

        # ---------------- live 回读（辅助）----------------
        live_msg4 = None
        live_rec = []
        if (not a.no_live_rec) and d59["msg"] and (d59["msg"] >> 28) == 0x11:
            try:
                live_msg4 = struct.unpack("<I", rd(cam, d59["msg"] + 4, 4, "msg+4", tries=2))[0]
                print("\n  live u32[msg+4] = %#x（msg=%#x；0 表示消息类型不符）"
                      % (live_msg4, d59["msg"]))
            except SystemExit:
                print("\n  live u32[msg+4] 读取失败（msg 已失效/不可映射）")
        for g in d59["groups"]:
            if not g["used"] or not (g["rec"] >> 28) == 0x11:
                continue
            try:
                g1c6c = struct.unpack("<I", rd(cam, g["rec"] + 0x1C6C, 4, "rec+1C6C", tries=2))[0]
                g1c68 = struct.unpack("<I", rd(cam, g["rec"] + 0x1C68, 4, "rec+1C68", tries=2))[0]
                live_rec.append((g["i"], hex(g["rec"]), g1c68, g1c6c))
            except SystemExit:
                live_rec.append((g["i"], hex(g["rec"]), None, None))
        if live_rec:
            print("  live record 回读（录制结束后可能已被下一次 Begin memset；仅辅助）：")
            for i, rec, v68, v6c in live_rec:
                print("    槽%-2d rec=%s u32[+1C68]=%s u32[+1C6C]=%s"
                      % (i, rec, hex(v68) if v68 is not None else "读失败",
                         hex(v6c) if v6c is not None else "读失败"))

        # ---------------- v5.5 历史 End 洞 / v5.4 Begin 洞 ----------------
        raw55 = rd(cam, HOLE_PA + D55["begin"], D55["end"] - D55["begin"], "hole55")
        if a.raw:
            print("\nraw hole v5.5 %#x..%#x: %s" % (D55["begin"], D55["end"], raw55.hex()))
        d55 = decode55(raw55)
        print("\n=== v5.5 End 历史洞（0x300 区；本 boot 已不执行，DRAM 保留作对照）===")
        print("  magic=%#x count=%d %s" % (d55["magic"], d55["count"],
              "（有历史数据）" if d55["magic"] == MAGIC55 else "（无历史数据/已覆盖）"))
        if d55["magic"] == MAGIC55:
            print("  %-3s %-18s %-11s %-11s %-6s %-6s" %
                  ("槽", "record", "1C68", "1C6C", "C98", "CA4"))
            for g in d55["groups"]:
                if g["used"]:
                    print("  %-3d %-18#x %-11#x %-11#x %-6d %-6d"
                          % (g["i"], g["rec"], g["f1C68"], g["f1C6C"], g["fC98"], g["fCA4"]))

        raw54 = rd(cam, HOLE_PA + D54["begin"], D54["end"] - D54["begin"], "hole54")
        if a.raw:
            print("\nraw hole v5.4 %#x..%#x: %s" % (D54["begin"], D54["end"], raw54.hex()))
        d54 = decode54(raw54)
        try:
            ev_live = struct.unpack("<I", rd(cam, EVENT["pa"], 4, "A6658", tries=2))[0]
        except SystemExit:
            ev_live = None
        d54["live_event"] = ev_live
        print("\n=== v5.4 Begin 洞（0x100 区；event @0x240 区）===")
        print("  magic=%#x count=%d %s；live A6658=%s（bit1=%s）"
              % (d54["magic"], d54["count"],
                 "（Begin cave 已执行）" if d54["magic"] == MAGIC54 else "（未执行）",
                 hex(ev_live) if ev_live is not None else "读失败",
                 ((ev_live >> 1) & 1) if ev_live is not None else "?"))
        if d54["magic"] == MAGIC54:
            print("  %-3s %-18s %-18s %-5s %-5s %-6s %-6s %s"
                  % ("槽", "LR", "plan", "C98", "CA4", "plan+0x10", "plan+0",
                     "event(b1)"))
            for g in d54["groups"]:
                if g["used"]:
                    print("  %-3d %-18#x %-18#x %-5d %-5d %-6d %-6d %#x(b1=%d)"
                          % (g["i"], g["lr"], g["plan"], g["c98"], g["ca4"],
                             g["p10"], g["p0"], g["ev"], (g["ev"] >> 1) & 1))

        # ---------------- 自动判读 ----------------
        j = judge(d59, d55, d54, live_msg4=live_msg4, hook_ok=gate["hook_end"])
        print("\n=== ★ 自动判读 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  => 【%s】%s" % (j["verdict"], j["label"]))
        print("  REFILL_RAN = %s   EVENT_ON = %s" % (j["refill_ran"], j["event_on"]))
        print("  判读码：HOOK_NOT_RUN / FILL_NOT_RUN / REFILL_RAN / REFILL_NOT_RUN / REFILL_ANOMALY")
        snap["fields"] = dict(v59=d59, v55=d55, v54=d54, live_msg4=live_msg4,
                              live_rec=live_rec)
        snap["derived"] = dict(gate=gate, judge=j)
    finally:
        try:
            cam.close()
        except Exception:
            pass

    if a.label:
        out = HERE / ("read_v59_%s.json" % a.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False))
        print("\n已保存 %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

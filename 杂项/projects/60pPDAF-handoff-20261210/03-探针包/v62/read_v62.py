#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v62.py -- v6.2「三时序记录对照探针」判读（live 门禁 + 洞解码 + 自动裁决）

用法（仓库根执行；服务模式 04DA:2370；60p 录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v62/read_v62.py
  .venv-mac/bin/python work/s9port/probe/v62/read_v62.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v62/read_v62.py --self-test   # 离线自测

读窗（PA 0x4_1A000000）：
  0x1500..0x15FF  v6.1 H6 End（已安装；End file 0xD40758）
                  0x1500 magic 0xD6D6 / 0x1504 count / 0x1508 idx
                  0x1510+idx*8 = x24 record / 0x1550+idx*4 = u32[rec+0x1C68]
                  0x1570+idx*4 = u32[rec+0x1C6C]（End 门） / 0x1590+idx*4 = u32[rec+0xC98]
  0x1800..0x18FF  H8 fill-post（file 0xD4BCD0，memcpy 之后）
                  0x1800 magic 0xD8D8 / 0x1804 count / 0x1808 idx
                  0x1840+idx*8 = x22 record / 0x1880+idx*4 = u32[x22+0x1C68]
                  0x18A0+idx*4 = u32[x22+0x1C6C]（fill 写的门） / 0x18C0+idx*4 = u32[x22+0xC98]
  0x1900..0x19FF  H9 begin-pre（file 0xD3B514，Begin memset 之前）
                  0x1900 magic 0xD9D9 / 0x1904 count / 0x1908 idx
                  0x1940+idx*8 = x23 record / 0x1980+idx*4 = u32[x23+0x1C6C]
                  0x19A0+idx*4 = u32[x23+0xC98]

自动裁决（互斥）：
  FILL_NOT_RUN      : H8 magic/count 无效（fill 写者 memcpy 后站点未执行）
  END_NOT_SEEN      : H6 End 无数据（v6.1 H6 未装/未触发，无法对照）
  BEGIN_NOT_RUN     : H9 Begin memset 前站点未执行
  DIFFERENT_RECORDS : (H8 record 集 ∪ H9 record 集) ∩ H6 End record 集 == ∅
                      ⇒ fill/begin 写到了别的记录，End 记录永远 0
  WIPE_CONFIRMED    : ∃ record R：H8 fill 门 u32[R+0x1C6C]!=0 且 H9 begin-pre 同记录
                      门!=0 且 H6 End 同记录门==0 ⇒ 描述符写到同一记录、在 Begin memset
                      前仍存在，随后被 memset 清掉（End 看到 0）
  FILL_GATE_NOT_OPEN: 记录有交集但 fill 门全 0（memcpy 内容异常/门字未写）
  BEGIN_GATE_CLOSED : fill 门已开、同记录 begin-pre 门全 0（fill 在 Begin 之后 / 时序错开）
  WIPE_NOT_CONFIRMED: 其余（典型=End 门仍非 0 ⇒ 本轮描述符存活到 End）
门定义：gate = u32[record+0x1C6C]；gate_open ⇔ gate != 0（fill 写 msg+4，实测值如
0x204502xx，不要求字面 1）。槽 = count & 7，先 ++ 再取槽，8 深环形。

退出码：0 = 判读完成且门禁 OK；2 = 门禁未过（hook 未装/未知）；1 = 读失败。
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
META = json.loads((HERE / "build_v62.json").read_text())


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE_PA = hx(META["hole"]["pa"])
CV = hx(META["caves"]["merged"]["va"])
CV_PA = hx(META["caves"]["merged"]["pa"])
CAVE = (HERE / "cave_v62.bin").read_bytes()
HOOK_PA = {k: hx(META["hooks"][k]["site_pa"]) for k in ("H8", "H9")}
HOOK_STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in ("H8", "H9")}
HOOK_NEW = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in ("H8", "H9")}

# 洞字段偏移（与 build_v62.py 一致；json 交叉断言）
H8D = dict(magic=0x1800, count=0x1804, idx=0x1808,
           rec=0x1840, u1c68=0x1880, u1c6c=0x18A0, c98=0x18C0)
H9D = dict(magic=0x1900, count=0x1904, idx=0x1908,
           rec=0x1940, u1c68=None, u1c6c=0x1980, c98=0x19A0)
H6D = dict(magic=hx(META["end_hole"]["layout"]["magic"]),
           count=hx(META["end_hole"]["layout"]["count"]),
           idx=hx(META["end_hole"]["layout"]["idx"]),
           rec=hx(META["end_hole"]["layout"]["records"]),
           u1c68=hx(META["end_hole"]["layout"]["u1c68"]),
           u1c6c=hx(META["end_hole"]["layout"]["u1c6c"]),
           c98=hx(META["end_hole"]["layout"]["c98"]))
MAGIC = dict(H6=0xD6D6, H8=0xD8D8, H9=0xD9D9)
WINDOWS = [(0x1500, 0x1600), (0x1800, 0x1900), (0x1900, 0x1A00)]
READ_BEGIN, READ_END = 0x1500, 0x1A00

# v6.1 H6 hook 现场（判定 End 采样点是否已安装）
V61 = ROOT / "work" / "s9port" / "probe" / "v61"
H6_HOOK = dict(pa=APP_PA + 0xD40758, stock=bytes.fromhex("098d83d2"), new=None)
if (V61 / "build_v61.json").exists():
    try:
        m61 = json.loads((V61 / "build_v61.json").read_text())
        H6_HOOK["new"] = bytes.fromhex(m61["hooks"]["H6"]["new_le"])
    except Exception:
        pass

GATE_OPEN = lambda v: v != 0


# ================================================================ 解码
def _used(count):
    if not count:
        return []
    return sorted({h & 7 for h in range(max(1, count - 7), count + 1)})


def decode(w15, w18, w19):
    """w15/w18/w19 = 三段原始洞字节（各 0x100B）。"""
    def g4(raw, base, off):
        return struct.unpack_from("<I", raw, off - base)[0]

    def g8(raw, base, off):
        return struct.unpack_from("<Q", raw, off - base)[0]

    d = dict(H6=dict(magic=g4(w15, 0x1500, H6D["magic"]),
                     count=g4(w15, 0x1500, H6D["count"])),
             H8=dict(magic=g4(w18, 0x1800, H8D["magic"]),
                     count=g4(w18, 0x1800, H8D["count"])),
             H9=dict(magic=g4(w19, 0x1900, H9D["magic"]),
                     count=g4(w19, 0x1900, H9D["count"])))
    for t, raw, base, D in (("H6", w15, 0x1500, H6D), ("H8", w18, 0x1800, H8D),
                            ("H9", w19, 0x1900, H9D)):
        d[t]["used"] = _used(d[t]["count"])
        ss = []
        for i in range(8):
            s = dict(i=i, used=i in d[t]["used"],
                     rec=g8(raw, base, D["rec"] + i * 8))
            for f in ("u1c68", "u1c6c", "c98"):
                off = D.get(f)
                s[f] = g4(raw, base, off + i * 4) if off is not None else None
            ss.append(s)
        d[t]["samples"] = ss
    return d


# ================================================================ 裁决
def _recs(d, t):
    return [s for s in d[t]["samples"] if s["used"] and s["rec"]]


def judge(d):
    out = dict(verdict=None, fill_run=False, begin_run=False, end_run=False,
               fset=[], bset=[], eset=[], overlap=[],
               wipe_records=[], gate_survived=[], reasons=[], next_step="",
               stats={})
    fill_run = d["H8"]["magic"] == MAGIC["H8"] and d["H8"]["count"] > 0
    begin_run = d["H9"]["magic"] == MAGIC["H9"] and d["H9"]["count"] > 0
    end_run = d["H6"]["magic"] == MAGIC["H6"] and d["H6"]["count"] > 0
    out.update(fill_run=fill_run, begin_run=begin_run, end_run=end_run)

    fs, bs, es = _recs(d, "H8"), _recs(d, "H9"), _recs(d, "H6")
    fset = sorted({s["rec"] for s in fs})
    bset = sorted({s["rec"] for s in bs})
    eset = sorted({s["rec"] for s in es})
    out.update(fset=fset, bset=bset, eset=eset)
    overlap = sorted((set(fset) | set(bset)) & set(eset))
    out["overlap"] = overlap
    out["stats"] = dict(
        H8=dict(count=d["H8"]["count"], magic=d["H8"]["magic"],
                recs=len(fset), gate_open=sum(1 for s in fs if GATE_OPEN(s["u1c6c"]))),
        H9=dict(count=d["H9"]["count"], magic=d["H9"]["magic"],
                recs=len(bset), gate_open=sum(1 for s in bs if GATE_OPEN(s["u1c6c"]))),
        H6=dict(count=d["H6"]["count"], magic=d["H6"]["magic"],
                recs=len(eset), gate_zero=sum(1 for s in es if not GATE_OPEN(s["u1c6c"]))))

    if not fill_run:
        out["verdict"] = "FILL_NOT_RUN"
        out["reasons"].append(
            "H8 magic=%#x count=%d ⇒ fill 写者 memcpy 后站点(0xD4BCD0)未命中"
            % (d["H8"]["magic"], d["H8"]["count"]))
        out["next_step"] = ("先看 live 门禁 hook_h8 是否本包 b；再确认录制确实走视频 capture "
                            "monitor 的填充分支（若 hook 已装仍 0 ⇒ 填充 memcpy 路径未进）")
        return out
    out["reasons"].append("H8 fill-post 命中 %d 次，记录 %d 个：%s"
                          % (d["H8"]["count"], len(fset), [hex(x) for x in fset]))
    for s in fs:
        out["reasons"].append(
            "  · H8 槽%d: rec=%#x  u32[+1C68]=%#x  u32[+1C6C]=%#x（%s） u32[+C98]=%#x"
            % (s["i"], s["rec"], s["u1c68"], s["u1c6c"],
               "门开" if GATE_OPEN(s["u1c6c"]) else "门=0", s["c98"]))
    if not end_run:
        out["verdict"] = "END_NOT_SEEN"
        out["reasons"].append("H6 magic=%#x count=%d ⇒ v6.1 H6 End 洞无数据"
                              % (d["H6"]["magic"], d["H6"]["count"]))
        out["next_step"] = ("确认 v6.1 H6 hook(file 0xD40758) 已装（live 门禁会打印）；"
                            "同一 boot 正常模式录制 ≥30s 后再读")
        return out
    out["reasons"].append("H6 End 命中 %d 次，记录 %d 个：%s"
                          % (d["H6"]["count"], len(eset), [hex(x) for x in eset]))
    for s in es:
        out["reasons"].append(
            "  · H6 槽%d: rec=%#x  u32[+1C68]=%#x  u32[+1C6C]=%#x（%s） u32[+C98]=%#x"
            % (s["i"], s["rec"], s["u1c68"], s["u1c6c"],
               "门开" if GATE_OPEN(s["u1c6c"]) else "门=0", s["c98"]))
    if not begin_run:
        out["verdict"] = "BEGIN_NOT_RUN"
        out["reasons"].append("H9 magic=%#x count=%d ⇒ Begin memset 前站点(0xD3B514)未命中"
                              % (d["H9"]["magic"], d["H9"]["count"]))
        out["next_step"] = ("Begin 未被触发（或 H9 未装）；只凭 fill/End 可先看 FILL 与 End "
                            "记录交集：%s" % [hex(x) for x in overlap])
        return out
    out["reasons"].append("H9 begin-pre 命中 %d 次，记录 %d 个：%s"
                          % (d["H9"]["count"], len(bset), [hex(x) for x in bset]))
    for s in bs:
        out["reasons"].append(
            "  · H9 槽%d: rec=%#x  u32[+1C6C]=%#x（%s） u32[+C98]=%#x"
            % (s["i"], s["rec"], s["u1c6c"],
               "门开（memset 前仍在）" if GATE_OPEN(s["u1c6c"]) else "门=0", s["c98"]))

    # ---- 记录集合裁决 ----
    if not overlap:
        out["verdict"] = "DIFFERENT_RECORDS"
        out["reasons"].append(
            "★ 记录集合无交集：fill/begin 写的是 %s，End 读的是 %s"
            % ([hex(x) for x in fset + bset], [hex(x) for x in eset]))
        out["next_step"] = ("fill 写到了别的记录（池/槽不同）⇒ End 记录永远 0。"
                            "下一步：用 H8 的 x22 与池全局指针反推 w1 槽号，与该池 5 槽记录对比；"
                            "查 End 记录的来源（cmd2 池槽位）")
        return out
    out["reasons"].append("★ 记录交集 %s" % [hex(x) for x in overlap])

    def gates(ss, rec):
        return [s["u1c6c"] for s in ss if s["rec"] == rec]

    wipe, gate_survived = [], []
    for R in overlap:
        fg, bg, eg = gates(fs, R), gates(bs, R), gates(es, R)
        out["reasons"].append(
            "  · rec=%#x: fill 门=%s / begin-pre 门=%s / End 门=%s"
            % (R, [hex(x) for x in fg] or "-", [hex(x) for x in bg] or "-",
               [hex(x) for x in eg] or "-"))
        if any(GATE_OPEN(x) for x in fg) and any(GATE_OPEN(x) for x in bg) \
                and any(not GATE_OPEN(x) for x in eg):
            wipe.append(R)
        elif any(GATE_OPEN(x) for x in fg) and any(GATE_OPEN(x) for x in eg):
            gate_survived.append(R)
    out["wipe_records"] = wipe
    out["gate_survived"] = gate_survived

    fill_open_ol = [R for R in overlap if any(GATE_OPEN(x) for x in gates(fs, R))]
    begin_open_ol = [R for R in overlap if any(GATE_OPEN(x) for x in gates(bs, R))]
    if wipe:
        out["verdict"] = "WIPE_CONFIRMED"
        out["reasons"].append("★ WIPE_CONFIRMED：%s 的 fill 门/begin-pre 门非 0，End 门为 0"
                              " ⇒ 描述符写到同一记录、Begin memset 前仍存在，随后被 memset 清掉"
                              % [hex(x) for x in wipe])
        out["next_step"] = ("确认时序：fill 在 Begin memset 之前完成、End 读同一条记录。"
                            "解法方向=在 memset 后（Begin 0xD3B51C memcpy 之后）重填 "
                            "record+0x1C68/+0x1C6C，或让 fill 针对 Begin 之后的新记录")
    elif not fill_open_ol:
        out["verdict"] = "FILL_GATE_NOT_OPEN"
        out["reasons"].append("交集记录的 fill 门全 0（memcpy 后 0x1C6C=0）⇒ 写者内容异常"
                              "（msg+4=0 或写入被覆盖）")
        out["next_step"] = "查 fill msg+4（门源）与 memcpy 目标是否被其它写者覆盖"
    elif not begin_open_ol:
        out["verdict"] = "BEGIN_GATE_CLOSED"
        out["reasons"].append("fill 门已开，但 begin-pre 同记录门全 0 ⇒ fill 发生在 Begin "
                              "memset 之后（或不是同一条记录生命周期）")
        out["next_step"] = ("比对 fill/begin 的 count 时序与 x22/x23 槽位；若 fill 晚于 memset，"
                            "则 WIPE 不成立，End 门应为开（再看 End）")
    elif any(not GATE_OPEN(x) for R in overlap for x in gates(es, R)):
        out["verdict"] = "WIPE_CONFIRMED"
        out["reasons"].append("★ 交集记录 End 门全 0 且 fill/begin-pre 门开 ⇒ 按 WIPE 处理")
    else:
        out["verdict"] = "WIPE_NOT_CONFIRMED"
        out["reasons"].append("fill/begin-pre/End 记录有交集，但未见『fill 门开→begin 门开→"
                              "End 门 0』完整链（End 门仍开 ⇒ 本轮描述符存活到 End）")
        out["next_step"] = ("本轮不是 WIPE 机理；按 End 侧 FILL/descriptor 已交付处理，"
                            "转查 End 之后的 StatPas/CE 链（v6.1 判读）")
    return out


# ================================================================ 离线自测
REC_A = 0x1_17B74398
REC_B = 0x1_17B76650
REC_C = 0x1_17B78908
OTHER = 0x1_16E64000


def _mk(h6=(), h8=(), h9=()):
    """合成三段 raw。samples: [(rec, u1c68, u1c6c, c98)] 依次写 count 次（槽先++）。"""
    bufs = {}
    for name, base, samples, D, magic in (
            ("H6", 0x1500, h6, H6D, MAGIC["H6"]),
            ("H8", 0x1800, h8, H8D, MAGIC["H8"]),
            ("H9", 0x1900, h9, H9D, MAGIC["H9"])):
        raw = bytearray(0x100)
        if samples:
            struct.pack_into("<I", raw, D["magic"] - base, magic)
            struct.pack_into("<I", raw, D["count"] - base, len(samples))
            for h, vals in enumerate(samples, 1):
                i = h & 7
                struct.pack_into("<Q", raw, D["rec"] - base + i * 8, vals[0])
                for k, f in enumerate(("u1c68", "u1c6c", "c98")):
                    off = D.get(f)
                    if off is not None:
                        struct.pack_into("<I", raw, off - base + i * 4,
                                         vals[k + 1] if vals[k + 1] is not None else 0)
        bufs[name] = bytes(raw)
    return bufs["H6"], bufs["H8"], bufs["H9"]


def self_test():
    print("=== read_v62 离线自测（合成洞数据，不连相机）===")
    cases = [
        ("FILL_NOT_RUN", _mk()),
        ("END_NOT_SEEN", _mk(h8=[(REC_A, 1, 0x20450291, 1)])),
        ("BEGIN_NOT_RUN", _mk(h6=[(REC_A, 0, 0, 1)],
                              h8=[(REC_A, 1, 0x20450291, 1)])),
        ("DIFFERENT_RECORDS", _mk(h6=[(REC_C, 0, 0, 1)],
                                  h8=[(REC_A, 1, 0x20450291, 1)],
                                  h9=[(REC_B, None, 0x20450291, 1)])),
        ("WIPE_CONFIRMED", _mk(h6=[(REC_A, 0, 0, 1)],
                               h8=[(REC_A, 1, 0x20450291, 1)],
                               h9=[(REC_A, None, 0x20450291, 1)])),
        ("FILL_GATE_NOT_OPEN", _mk(h6=[(REC_A, 0, 0, 1)],
                                   h8=[(REC_A, 1, 0, 1)],
                                   h9=[(REC_A, None, 0, 1)])),
        ("BEGIN_GATE_CLOSED", _mk(h6=[(REC_A, 0, 0, 1)],
                                  h8=[(REC_A, 1, 0x20450291, 1)],
                                  h9=[(REC_A, None, 0, 1)])),
        ("WIPE_NOT_CONFIRMED", _mk(h6=[(REC_A, 0, 0x20450291, 1)],
                                   h8=[(REC_A, 1, 0x20450291, 1)],
                                   h9=[(REC_A, None, 0x20450291, 1)])),
    ]
    fail = 0
    for i, (want, raws) in enumerate(cases, 1):
        j = judge(decode(*raws))
        ok = j["verdict"] == want
        print("  [%s] case%d: verdict=%s（want %s）"
              % ("PASS" if ok else "FAIL", i, j["verdict"], want))
        if not ok:
            fail += 1
            for r in j["reasons"][-4:]:
                print("        ", r)
    # 细节断言
    j = judge(decode(*cases[4][1]))
    ok = j["overlap"] == [REC_A] and j["wipe_records"] == [REC_A] \
        and j["stats"]["H8"]["gate_open"] == 1 and j["stats"]["H6"]["gate_zero"] == 1
    print("  [%s] WIPE 细节：overlap/wipe_records/gate 统计" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    j = judge(decode(*cases[3][1]))
    ok = j["fset"] == [REC_A] and j["bset"] == [REC_B] and j["eset"] == [REC_C] \
        and j["overlap"] == []
    print("  [%s] DIFFERENT_RECORDS 细节：三段记录集各自独立" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # 槽轮转 / count 解码
    d = decode(*_mk(h8=[(REC_A, 1, 0x20450291, 1)] * 9))
    ok = d["H8"]["used"] == list(range(8)) and d["H8"]["count"] == 9
    print("  [%s] 槽映射：H8 count=9 → 覆盖 8 槽" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    d = decode(*_mk(h9=[(REC_B, None, 0x99AABBCC, 0x12345678)]))
    ok = d["H9"]["samples"][1]["u1c6c"] == 0x99AABBCC \
        and d["H9"]["samples"][1]["c98"] == 0x12345678 \
        and d["H9"]["samples"][1]["u1c68"] is None
    print("  [%s] H9 字段解码：1C6C/C98 原样、1C68 无该采样点" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # json 布局 vs 本脚本常量
    ok = H8D["magic"] == 0x1800 and H9D["magic"] == 0x1900 \
        and H6D["rec"] == 0x1510 and H6D["u1c68"] == 0x1550 and H6D["u1c6c"] == 0x1570
    print("  [%s] 洞布局常量与 build_v62.json 一致" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    print("=== 自测 %s（%d 失败）===" % ("PASS" if not fail else "FAIL", fail))
    return 1 if fail else 0


# ================================================================ live 判读
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default=None)
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="离线合成数据自测（不连相机）")
    args = ap.parse_args()
    if args.self_test:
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

    snap = dict(label=args.label, version=META["version"])
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        # ---------------- live 门禁 ----------------
        print("=== live 门禁（v6.2：cave + 2 hook + v6.1 H6 hook，全部只读）===")
        gate = {}
        lv = rd(c, CV_PA, len(CAVE), "cave_v62")
        gate["cave"] = lv == CAVE
        print("  cave_v62  file 0x%04X PA %#011x len %3d: %s"
              % (META["caves"]["merged"]["file"], CV_PA, len(CAVE),
                 "OK(cave_v62.bin)" if gate["cave"] else "!! 非本包（未装/被覆盖）"))
        for k in ("H8", "H9"):
            lv = rd(c, HOOK_PA[k], 4, "hook_" + k)
            gate["hook_" + k] = lv == HOOK_NEW[k]
            print("  hook_%-2s file %#08X: %s %s"
                  % (k, META["hooks"][k]["file"], lv.hex(),
                     "OK(本包 b)" if gate["hook_" + k] else
                     ("stock（未装）" if lv == HOOK_STOCK[k] else "!! 未知值")))
        lvh6 = rd(c, H6_HOOK["pa"], 4, "hook_H6")
        gate["hook_H6"] = (lvh6 == H6_HOOK["new"]) if H6_HOOK["new"] else None
        print("  hook_H6 file 0xD40758（v6.1）: %s %s"
              % (lvh6.hex(),
                 "OK(v6.1 b)" if gate["hook_H6"] else
                 ("stock（v6.1 未装 ⇒ End 无数据）" if lvh6 == H6_HOOK["stock"]
                  else "未知值")))
        gate["installed"] = all(gate["hook_" + k] for k in ("H8", "H9"))
        print("  门禁 => %s（v6.2 installed=%s cave=%s；H6=%s）"
              % ("ALL PASS" if gate["installed"] else "FAIL（v6.2 hook 未装/未知）",
                 gate["installed"], gate["cave"], gate["hook_H6"]))

        # ---------------- 读洞（三段） ----------------
        raws, hexes = {}, {}
        for lo, hi in WINDOWS:
            raws[lo] = rd(c, HOLE_PA + lo, hi - lo, "hole-%#x" % lo)
            hexes[lo] = raws[lo].hex()
        if args.raw:
            for lo, _ in WINDOWS:
                print("\nraw hole %#x..%#x: %s" % (lo, lo + 0x100, hexes[lo]))
        d = decode(raws[0x1500], raws[0x1800], raws[0x1900])

        print("\n=== 洞原始样本（PA %#x；读 %#x..%#x）===" % (HOLE_PA, READ_BEGIN, READ_END))
        for t, label, extra in (
                ("H6", "v6.1 H6 End（file 0xD40758）", "End 消费现场"),
                ("H8", "H8 fill-post（file 0xD4BCD0，memcpy 之后）", "fill 写入现场"),
                ("H9", "H9 begin-pre（file 0xD3B514，memset 之前）", "Begin memset 前现场")):
            D = d[t]
            print("\n  [%s] magic=%#x（%s） count=%d 覆盖槽=%s  %s"
                  % (t, D["magic"], "OK" if D["magic"] == MAGIC[t] else "未执行",
                     D["count"], D["used"], extra))
            print("     %-3s %-18s %-12s %-12s %-12s"
                  % ("槽", "record", "u32[+1C68]", "u32[+1C6C]", "u32[+C98]"))
            for s in D["samples"]:
                if not s["used"]:
                    continue
                print("     %-3d %-18s %-12s %-12s %-12s"
                      % (s["i"], hex(s["rec"]),
                         ("%#x" % s["u1c68"]) if s["u1c68"] is not None else "（未采）",
                         hex(s["u1c6c"]), hex(s["c98"])))
        st = judge(decode(*[raws[lo] for lo in (0x1500, 0x1800, 0x1900)]))["stats"]
        print("\n  统计：H8 count=%d recs=%d 门开=%d / H9 count=%d recs=%d 门开=%d / "
              "H6 count=%d recs=%d 门=0=%d"
              % (st["H8"]["count"], st["H8"]["recs"], st["H8"]["gate_open"],
                 st["H9"]["count"], st["H9"]["recs"], st["H9"]["gate_open"],
                 st["H6"]["count"], st["H6"]["recs"], st["H6"]["gate_zero"]))

        # ---------------- 自动裁决 ----------------
        j = judge(d)
        print("\n=== ★ 自动裁决 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  fill_run=%s begin_run=%s end_run=%s  overlap=%s"
              % (j["fill_run"], j["begin_run"], j["end_run"],
                 [hex(x) for x in j["overlap"]]))
        print("  => 【%s】" % j["verdict"])
        if j["next_step"]:
            print("     下一步：", j["next_step"])
        print("  判读码：WIPE_CONFIRMED / DIFFERENT_RECORDS / FILL_NOT_RUN / END_NOT_SEEN /")
        print("          BEGIN_NOT_RUN / FILL_GATE_NOT_OPEN / BEGIN_GATE_CLOSED / WIPE_NOT_CONFIRMED")
        snap["fields"] = d
        snap["raw"] = {hex(k): v.hex() for k, v in raws.items()}
        snap["derived"] = dict(gate=gate, judge=j)
    finally:
        try:
            c.close()
        except Exception:
            pass

    if args.label:
        out = HERE / ("read_v62_%s.json" % args.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False))
        print("\n快照已存: %s" % out)
    print("\n判读完成。")
    return 0 if snap["derived"]["gate"]["installed"] else 2


if __name__ == "__main__":
    sys.exit(main())

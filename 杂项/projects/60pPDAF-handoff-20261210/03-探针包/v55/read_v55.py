#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v55.py -- v5.5 End 侧 record 描述符探针判读：live 门禁 + 洞解码 + 自动判读

用法（仓库根执行；服务模式 2370，录制结束→电源周期后）：
  python work/s9port/probe/v55/read_v55.py
  python work/s9port/probe/v55/read_v55.py --label 60p --raw
  python work/s9port/probe/v55/read_v55.py --self-test     # 离线自测（不连相机）

live 门禁（全部只读）：
  cave2  file 0x1E90 PA 0x4_1CA37E90 len 220  == cave_v55.bin
  hook2  file 0xD40758 PA 0x4_1D776758       ∈ {stock 098d83d2, 本包 b}（==本包才算装）
  h1v3   SDM10 192B(+0x8E=1) + map/TG/VdOut/T0 四段（m7_payload[0:245]，只读核对）
  E1     file 0x89F834 PA 0x4_1D2D5834       ∈ {stock 60260034, NOP 1f2003d5}
  E2     file 0x89BFF0 PA 0x4_1D2D1FF0       ∈ {stock 22144038, mov w2,#1 22008052}

洞解码（PA 0x4_1A000000，读 0x300..0x440）：
  0x300 magic 0xB9B9 / 0x304 count / idx=count&7；
  0x340+idx*8 record 指针；0x380/0x3A0/0x3C0/0x3E0/0x400 +idx*4 =
  u32[record+0x1C68]/[+0x1C6C]/[+0xC98]/[+0xCA4]/[+0x22B0]；
  0x420+idx*4 = u32[VA 0x1_160B6658]（事件 A6658，bit1=J1）。

自动判读（互斥主判 + EVENT_ON 标志）：
  HOOK_NOT_RUN : magic/count 无效 ⇒ cave 未执行（hook 未装/End 未调用/未录制）
  REC_NULL     : count>0 但 8 组 record 全为 0/越界 ⇒ End 现场拿不到 record 指针
  DESC_PRESENT : 任一有效 record 的 +0x1C6C != 0 ⇒ PAS 描述符已被跨组件回填（★ 决定性）
  DESC_NULL    : 有效 record 的 +0x1C68/+0x1C6C 全 0（或仅 1C68 非 0 而门=0）
                 ⇒ End 侧 param+0x90=NULL，app 侧不可达（跨组件未回填）
  EVENT_ON     : 任一执行 A6658 bit1=1 ⇒ J1（PAS/PD 使能事件）已产生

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
META = json.loads((HERE / "build_v55.json").read_text())
CAVE = (HERE / "cave_v55.bin").read_bytes()

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
CAVE_PA = int(META["cave"]["pa"], 16)            # 0x4_1CA37E90
HOOK_PA = int(META["hook"]["site_pa"], 16)       # 0x4_1D776758
HOLE_PA = int(META["hole"]["pa"], 16)            # 0x4_1A000000
HOOK_STOCK = bytes.fromhex(META["hook"]["orig_le"])
HOOK_NEW = bytes.fromhex(META["hook"]["new_le"])

# ---- 前序包只读门禁（不写）----
M7 = ROOT / "work" / "mode7"
SDM10 = dict(file=0x20C3F60, len=192, payload_off=0)      # PA 0x4_1EAF9F60
H1V3_FOUR = [
    dict(name="map[10]", file=0x20BADD2, len=1, payload_off=192),
    dict(name="TG(10,5994)", file=0x20BDB4C, len=4, payload_off=193),
    dict(name="VdOut[10]", file=0x20BB438, len=44, payload_off=197),
    dict(name="T0[46]", file=0x209E8C8, len=4, payload_off=241),
]
E1 = dict(file=0x89F834, stock="60260034", new="1f2003d5", name="E1 cbz->NOP")
E2 = dict(file=0x89BFF0, stock="22144038", new="22008052", name="E2 mov w2,#1")

EVENT = dict(va=0x1_160B6658, pa=0x4_160B6658)
REC_MIN, REC_MAX = 0x1_0F000000, 0x1_40000000

# 洞字段偏移
D = dict(magic=0x300, count=0x304, rec=0x340, f1C68=0x380, f1C6C=0x3A0,
         fC98=0x3C0, fCA4=0x3E0, f22B0=0x400, event=0x420,
         begin=0x300, end=0x440)


# ================================================================ 解码 / 判读
def decode(hole_raw):
    """hole_raw 从洞 +0x300 起。返回 dict（magic/count/groups[8]/used[8]）。"""
    base = D["begin"]

    def g4(off, raw=hole_raw):
        return struct.unpack_from("<I", raw, off - base)[0]

    def g8(off, raw=hole_raw):
        return struct.unpack_from("<Q", raw, off - base)[0]

    d = dict(magic=g4(D["magic"]), count=g4(D["count"]), groups=[])
    cnt = d["count"]
    used = set()
    if cnt:
        for k in range(max(1, cnt - 7), cnt + 1):     # 最近 min(count,8) 次执行的槽
            used.add(k & 7)
    d["used"] = sorted(used)
    for i in range(8):
        d["groups"].append(dict(
            i=i, used=i in used,
            rec=g8(D["rec"] + i * 8),
            f1C68=g4(D["f1C68"] + i * 4),
            f1C6C=g4(D["f1C6C"] + i * 4),
            fC98=g4(D["fC98"] + i * 4),
            fCA4=g4(D["fCA4"] + i * 4),
            f22B0=g4(D["f22B0"] + i * 4),
            ev=g4(D["event"] + i * 4),
        ))
    return d


def rec_in_range(v):
    return REC_MIN <= v < REC_MAX


def judge(d):
    """返回 dict(verdict, event_on, label, reasons, next_step, rec_valid, ...)。"""
    out = dict(verdict=None, event_on=False, label="", reasons=[], next_step="",
               rec_valid=[], rec_invalid=[], rec_null=[], n_used=len(d["used"]))
    if d["magic"] != 0xB9B9 or d["count"] == 0:
        out.update(verdict="HOOK_NOT_RUN",
                   label="cave 未执行：magic=%#x count=%d（hook2 未装 / End 未调用 / 未录制）"
                         % (d["magic"], d["count"]),
                   reasons=["magic 应为 0xB9B9", "count 应 >0",
                            "先查 live 门禁 hook2==本包 b、cave2==cave_v55.bin"],
                   next_step="确认门禁 cave2/hook2 OK；再确认这次 boot 真的录了 60p≥30s；"
                             "若仍 count=0，查 End 0xD3F920 是否在该录制模式执行")
        return out
    used = [g for g in d["groups"] if g["used"]]
    valid = [g for g in used if g["rec"] and rec_in_range(g["rec"])]
    invalid = [g for g in used if not (g["rec"] and rec_in_range(g["rec"]))]
    out["rec_valid"] = [g["i"] for g in valid]
    out["rec_invalid"] = [(g["i"], hex(g["rec"])) for g in invalid]
    out["reasons"].append("count=%d，已覆盖槽 %s（最近 %d 次执行）"
                          % (d["count"], d["used"], len(d["used"])))
    if not valid:
        out.update(verdict="REC_NULL",
                   label="End 现场 record 指针全为 0/越界（%s）⇒ 采样不到记录描述符"
                         % out["rec_invalid"],
                   reasons=out["reasons"] + [
                       "有效 record 0 组；x24 可能尚未由 Begin 建立/已被释放",
                       "对照 v5.4：Begin 侧 plan 正常 ⇒ 更可能 End 现场 x24 口径不同"],
                   next_step="确认 hook 站点是否真的是 End 的 record 现场（x24）；"
                             "或改采 Begin 返回/param+0x40 的 record")
        return out
    present = [g for g in valid if g["f1C6C"] != 0]
    gate_off = [g for g in valid if g["f1C6C"] == 0 and (g["f1C68"] != 0 or g["f22B0"] != 0)]
    allzero = [g for g in valid if g["f1C68"] == 0 and g["f1C6C"] == 0]
    evbit = [g for g in used if g["ev"] & 2]
    out["event_on"] = bool(evbit)
    for g in valid:
        out["reasons"].append(
            "组%d: record=%#x 1C68=%#x 1C6C=%#x C98=%d CA4=%d 22B0=%#x event=%#x(bit1=%d)"
            % (g["i"], g["rec"], g["f1C68"], g["f1C6C"], g["fC98"], g["fCA4"],
               g["f22B0"], g["ev"], (g["ev"] >> 1) & 1))
    if present:
        out.update(verdict="DESC_PRESENT",
                   label="★ record+0x1C6C != 0（组 %s）⇒ PAS 描述符已被跨组件回填，"
                         "End 侧 param+0x90 != NULL" % [g["i"] for g in present],
                   next_step="跨组件假设成立 ⇒ 缺口在更下游（StatPas/CE 配置、事件 J1）；"
                             "对照 eventA6658 bit1：%s" % ("=1 EVENT_ON" if evbit else "=0 仍未产生"))
    elif allzero and not gate_off:
        out.update(verdict="DESC_NULL",
                   label="有效 record 的 +0x1C68/+0x1C6C 全 0 ⇒ PAS 描述符不存在"
                         "（End 侧 csel ⇒ param+0x90=NULL；RTOS 未回填）",
                   next_step="记录该组 C98/CA4 与 event：若 pas=1 而描述符空 ⇒ "
                             "app 侧无法补齐（固件级边界，需 RTOS/ISP 侧）；"
                             "若 pas=0 ⇒ 先解决上游门（h1v3+0x8E / E1 / E2）")
    else:
        # 1C68 非 0 但门 1C6C=0（或只有 22B0 非 0）：End 的 csel 仍会给 NULL
        out.update(verdict="DESC_NULL",
                   label="record+0x1C68 有非 0 内容但门 +0x1C6C=0（组 %s）⇒ End 仍判 NULL"
                         % [g["i"] for g in gate_off],
                   next_step="1C6C 门恒 0：描述符结构未建立/门字段在 +4；检查 record+0x1C68 区"
                             "是否被写半结构（RTOS 只填了低 4B？）")
    if evbit:
        out["reasons"].append("EVENT_ON：eventA6658 bit1=1 的组 %s"
                              % [(g["i"], hex(g["ev"])) for g in evbit])
    else:
        out["reasons"].append("eventA6658 bit1=0（J1/PAS 使能事件未产生）")
    out["reasons"].append("record 侧 pas 交叉核对：C98=%s CA4=%s（v5.4 plan 侧应同为 1）"
                          % ([g["fC98"] for g in valid], [g["fCA4"] for g in valid]))
    return out


def judge_name(j):
    return j["verdict"] + ("+EVENT_ON" if j["event_on"] else "")


# ================================================================ 离线自测
def _mk(count=1, slots=None, ev=0, magic=0xB9B9):
    """合成洞 raw（0x300..0x440）。slots: {idx: (rec,1C68,1C6C,C98,CA4,22B0)}"""
    raw = bytearray(D["end"] - D["begin"])
    struct.pack_into("<II", raw, 0, magic, count)

    def w4(off, v):
        struct.pack_into("<I", raw, off - D["begin"], v & 0xFFFFFFFF)

    def w8(off, v):
        struct.pack_into("<Q", raw, off - D["begin"], v & 0xFFFFFFFFFFFFFFFF)

    for idx, vals in (slots or {}).items():
        rec, a, b, c, e, f = vals
        w8(D["rec"] + idx * 8, rec)
        w4(D["f1C68"] + idx * 4, a)
        w4(D["f1C6C"] + idx * 4, b)
        w4(D["fC98"] + idx * 4, c)
        w4(D["fCA4"] + idx * 4, e)
        w4(D["f22B0"] + idx * 4, f)
        w4(D["event"] + idx * 4, ev)
    return bytes(raw)


def self_test():
    print("=== read_v55 离线自测（合成洞数据，不连相机）===")
    cases = []
    # 1) HOOK_NOT_RUN
    d = decode(_mk(magic=0, count=0))
    cases.append(("HOOK_NOT_RUN", judge(d)))
    # 2) REC_NULL：count=3 覆盖槽 1,2,3 全 0
    d = decode(_mk(count=3))
    cases.append(("REC_NULL", judge(d)))
    # 3) DESC_NULL：record 有效，字段全 0
    d = decode(_mk(count=1, slots={1: (0x1_16E63000, 0, 0, 1, 1, 0)}))
    cases.append(("DESC_NULL", judge(d)))
    # 4) DESC_NULL + EVENT_ON
    d = decode(_mk(count=1, slots={1: (0x1_16E63000, 0, 0, 1, 1, 0)}, ev=0x00040002))
    cases.append(("DESC_NULL", judge(d)))
    # 5) DESC_PRESENT + EVENT_ON
    d = decode(_mk(count=2, slots={1: (0x1_16E63000, 0x11112222, 0x1, 1, 1, 0),
                                   2: (0x1_16E64000, 0, 0, 0, 0, 0)}, ev=0x2))
    cases.append(("DESC_PRESENT", judge(d)))
    # 6) DESC_NULL 但 1C68 非 0 且门=0（End 仍 NULL）
    d = decode(_mk(count=1, slots={1: (0x1_16E63000, 0xDEAD, 0, 0, 0, 0)}))
    cases.append(("DESC_NULL", judge(d)))

    fail = 0
    for i, (want, j) in enumerate(cases, 1):
        got = j["verdict"]
        ok = got == want
        ev_want = (i in (4, 5))
        ok_ev = j["event_on"] == ev_want
        print("  [%s] case%d: verdict=%s（want %s） event_on=%s（want %s）"
              % ("PASS" if ok and ok_ev else "FAIL", i, got, want, j["event_on"], ev_want))
        if not (ok and ok_ev):
            fail += 1
    # 槽映射自检：count=9 ⇒ used 全 8 组；count=1 ⇒ 只有组 1
    d = decode(_mk(count=9))
    ok = d["used"] == list(range(8))
    d1 = decode(_mk(count=1))
    ok = ok and d1["used"] == [1]
    d5 = decode(_mk(count=5))
    ok = ok and d5["used"] == [1, 2, 3, 4, 5]
    print("  [%s] 槽映射：count=9→8 组 / count=1→[1] / count=5→[1..5]"
          % ("PASS" if ok else "FAIL"))
    if not ok:
        fail += 1
    print("=== 自测 %s（%d 失败）===" % ("PASS" if not fail else "FAIL", fail))
    return 1 if fail else 0


# ================================================================ live 判读
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default=None)
    ap.add_argument("--diff", default=None, help="与之前 read_v55_<label>.json 对照")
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

    payload = (M7 / "m7_payload.bin").read_bytes() if (M7 / "m7_payload.bin").exists() else b""
    snap = dict(label=args.label)
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        print("=== live 门禁（v5.5：cave2/hook2/h1v3/E1/E2，全部只读）===")
        gate = {}
        cave_live = rd(c, CAVE_PA, len(CAVE), "cave2")
        gate["cave2"] = cave_live == CAVE
        print("  cave2  %#011x len %d: %s" % (CAVE_PA, len(CAVE),
                                              "OK(cave_v55.bin)" if gate["cave2"] else "!! 非本包"))
        hook_live = rd(c, HOOK_PA, 4, "hook2")
        gate["hook2"] = hook_live == HOOK_NEW
        gate["hook2_stock"] = hook_live == HOOK_STOCK
        print("  hook2  %#011x: %s %s" % (HOOK_PA, hook_live.hex(),
                                          "OK(本包 b)" if gate["hook2"] else
                                          ("stock（未装）" if gate["hook2_stock"] else "!! 未知值")))
        # h1v3（只读核对：SDM10 192 + 四段）
        sdm_pa = APP_PA + SDM10["file"]
        sdm = rd(c, sdm_pa, SDM10["len"], "SDM10")
        sdm_ok = bool(payload) and sdm == payload[0:SDM10["len"]]
        four_ok = bool(payload)
        four = []
        for seg in H1V3_FOUR:
            want = payload[seg["payload_off"]:seg["payload_off"] + seg["len"]] if payload else b""
            live = rd(c, APP_PA + seg["file"], seg["len"], seg["name"])
            four.append((seg["name"], live.hex(), bool(want) and live == want))
            four_ok &= bool(want) and live == want
        gate["h1v3"] = sdm_ok and four_ok
        print("  h1v3   SDM10 192B: %s（+0x8E=%#x）；四段 %s"
              % ("OK(==payload)" if sdm_ok else "!! != payload", sdm[0x8E],
                 "ALL OK" if four_ok else "FAIL"))
        for nm, lv, ok in four:
            print("         %-12s %s %s" % (nm, lv, "OK" if ok else "!! != payload"))
        e1 = rd(c, APP_PA + E1["file"], 4, "E1")
        gate["e1"] = e1.hex() in (E1["stock"], E1["new"])
        print("  E1     0x%06X: %s %s" % (E1["file"], e1.hex(),
                                            "NOP" if e1.hex() == E1["new"] else
                                            ("stock" if e1.hex() == E1["stock"] else "!! 未知")))
        e2 = rd(c, APP_PA + E2["file"], 4, "E2")
        gate["e2"] = e2.hex() in (E2["stock"], E2["new"])
        print("  E2     0x%06X: %s %s" % (E2["file"], e2.hex(),
                                            "mov w2,#1" if e2.hex() == E2["new"] else
                                            ("stock" if e2.hex() == E2["stock"] else "!! 未知")))
        gate["all"] = all(gate[k] for k in ("cave2", "hook2", "h1v3", "e1", "e2"))
        print("  门禁 => %s" % ("ALL PASS" if gate["all"] else "部分 FAIL（洞数据仍可读，结论要打折）"))

        # ---------------- 洞解码 ----------------
        hole_raw = rd(c, HOLE_PA + D["begin"], D["end"] - D["begin"], "hole")
        if args.raw:
            print("\nraw hole %#x..%#x: %s" % (D["begin"], D["end"], hole_raw.hex()))
        d = decode(hole_raw)
        print("\n=== 洞字段（PA %#x，读 %#x..%#x）==="
              % (HOLE_PA, D["begin"], D["end"]))
        print("  magic=%#x count=%d 覆盖槽=%s  %s"
              % (d["magic"], d["count"], d["used"],
                 "（v5.5 cave 已执行）" if d["magic"] == 0xB9B9 else "（未执行）"))
        print("  %-3s %-18s %-11s %-11s %-6s %-6s %-11s %s"
              % ("组", "record(x24)", "rec+1C68", "rec+1C6C", "C98", "CA4",
                 "rec+22B0", "eventA6658(bit1)"))
        for g in d["groups"]:
            if not g["used"]:
                continue
            print("  %-3d %-18s %-11s %-11s %-6d %-6d %-11s %#x(bit1=%d)"
                  % (g["i"], hex(g["rec"]), hex(g["f1C68"]), hex(g["f1C6C"]),
                     g["fC98"], g["fCA4"], hex(g["f22B0"]), g["ev"], (g["ev"] >> 1) & 1))
        unused = [g["i"] for g in d["groups"] if not g["used"]]
        print("  未覆盖槽：%s（count<8 时正常；第 k 次写组 k&7，首次写组 1）" % (unused,))

        # ---------------- 自动判读 ----------------
        j = judge(d)
        print("\n=== ★ 自动判读 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  => 【%s】%s" % (j["verdict"], j["label"]))
        print("  EVENT_ON = %s" % j["event_on"])
        if j["next_step"]:
            print("     下一步：", j["next_step"])
        print("  判读码定义：HOOK_NOT_RUN / REC_NULL / DESC_NULL / DESC_PRESENT / EVENT_ON")
        snap["fields"] = dict(magic=d["magic"], count=d["count"], groups=d["groups"])
        snap["derived"] = dict(gate=gate, judge=j)
    finally:
        try:
            c.close()
        except Exception:
            pass

    if args.label:
        out = HERE / ("read_v55_%s.json" % args.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False))
        print("\n快照已存: %s" % out)
    if args.diff:
        prev = json.loads(Path(args.diff).read_text())
        pf = prev.get("fields", {})
        print("\n=== 与 %s 对照 ===" % args.diff)
        for k in ("magic", "count"):
            if pf.get(k) != snap["fields"][k]:
                print("  %s: %s -> %s" % (k, pf.get(k), snap["fields"][k]))
        pj = (prev.get("derived") or {}).get("judge") or {}
        j = snap["derived"]["judge"]
        if pj.get("verdict") != j["verdict"]:
            print("  判读: %s -> %s" % (pj.get("verdict"), j["verdict"]))
        if bool(pj.get("event_on")) != j["event_on"]:
            print("  EVENT_ON: %s -> %s" % (pj.get("event_on"), j["event_on"]))
    print("\n判读完成。")
    return 0 if snap["derived"]["gate"]["all"] else 2


if __name__ == "__main__":
    sys.exit(main())

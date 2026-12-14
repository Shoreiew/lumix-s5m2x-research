#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v65.py -- v6.5「G2 调用点现场采样」判读：live 门禁 + 洞解码 + DESC_*/CTX_FLAGS

用法（仓库根执行；服务模式 2370，本轮录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v65/read_v65.py
  .venv-mac/bin/python work/s9port/probe/v65/read_v65.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v65/read_v65.py --self-test   # 离线自测

只读对象：
  live 门禁   cave_v65（file 0x2100, 256B） + hook_H（file 0x89C438: stock 06fbff97 / 本包 b）
              上下文：0x89C430 mov x1,x19 / 0x89C434 add x0,sp,#0x358 / G2 0x89B050 首条 mov x2,#0
  洞 0x1E00   magic 0xDEDE / count / idx=count&7
              0x1E40+idx*8 = x0(desc)      0x1E80+idx*8 = x1(ctx)
              0x1EC0+idx*4 = u32[x0]（= desc[0..3]，8 组）
              0x1EE0/0x1EE4/0x1EE8/0x1EEC = u32[desc+8]/+0x10/+0x18/+0x20（最新一组 4 个数值门）
              0x1F00+idx*4 = u32[ctx+0x3C]（8 组 pas 标志）

判读码：
  DESC_ZERO     : G2 入口 desc[0..3] 全 0（G2 会按位清 ctx+0x3C..0x3F）
  DESC_NUM_GATE : desc[0..3] ≠ 0 但数值门有 0（/≤0x3F）
  DESC_OK       : desc[0..3] 全非 0 且四个数值门全非 0
  CTX_FLAGS     : ctx+0x3C 8 组样本的 zero/nonzero 分布与 top 值
  结论：G2 为何清 pas（desc 构建为 0 / G2 前已 0 / G2 不会清）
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
META = json.loads((HERE / "build_v65.json").read_text())
CAVE = (HERE / "cave_v65.bin").read_bytes()

APP_PA = int(META["app"]["pa"], 16)
CAVE_PA = int(META["cave"]["pa"], 16)
HOLE_PA = int(META["hole"]["pa"], 16)
H0 = int(META["hole"]["off"], 16)
MAGIC = int(META["hole"]["magic"], 16)
SITE = META["site"]
APP_VA = int(META["app"]["va"], 16)
CTX_NAMES = {0x89C430: "mov x1,x19（ctx）", 0x89C434: "add x0,sp,#0x358（desc）",
             0x89B050: "G2 mov x2,#0"}

# 洞内偏移
OFF = dict(magic=0x000, count=0x004, idx=0x008, x0_ring=0x040, x1_ring=0x080,
           desc_ring=0x0C0, gate8=0x0E0, gate10=0x0E4, gate18=0x0E8, gate20=0x0EC,
           ctx_ring=0x100)
HOLE_LEN = 0x120
GATE_NAMES = [("gate8", "desc[8]"), ("gate10", "desc[0x10]"),
              ("gate18", "desc[0x18]"), ("gate20", "desc[0x20]")]


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def _g4(raw, off):
    return struct.unpack_from("<I", raw, off)[0]


def _g8(raw, off):
    return struct.unpack_from("<Q", raw, off)[0]


def used_slots(count, mask):
    """count 先 ++ 再 idx=count&mask ⇒ 第 k 次调用写槽 k&mask。返回 [(k, slot)] 覆盖到的槽。"""
    if count <= 0:
        return []
    if count >= mask + 1:
        return [(k, k & mask) for k in range(count - mask, count + 1)]
    return [(k, k & mask) for k in range(1, count + 1)]


def slot_of(count, mask=7):
    return count & mask if count > 0 else None


def decode(raw):
    """raw = 洞 0x1E00..0x1F20 连续区。"""
    count = _g4(raw, OFF["count"])
    d = dict(magic=_g4(raw, OFF["magic"]), count=count, idx=_g4(raw, OFF["idx"]),
             x0_ring=[_g8(raw, OFF["x0_ring"] + 8 * i) for i in range(8)],
             x1_ring=[_g8(raw, OFF["x1_ring"] + 8 * i) for i in range(8)],
             desc_ring=[_g4(raw, OFF["desc_ring"] + 4 * i) for i in range(8)],
             ctx_ring=[_g4(raw, OFF["ctx_ring"] + 4 * i) for i in range(8)],
             gates={k: _g4(raw, OFF[k]) for k, _ in GATE_NAMES})
    return d


def ring_vals(vals, count, mask):
    return [vals[s] for _, s in used_slots(count, mask)]


def top(counter, n=8):
    tot = max(1, sum(counter.values()))
    return [dict(value=hex(v), count=c, pct=round(100.0 * c / tot, 1))
            for v, c in counter.most_common(n)]


def judge(dec, gate=None):
    gate = gate or {}
    reasons = []
    count = dec["count"]
    holes_ok = dec["magic"] == MAGIC
    cave_ok = gate.get("cave", True)
    hook_ok = gate.get("hook_H", True)
    installed = holes_ok and cave_ok and hook_ok

    # 用到槽的值
    x0v = ring_vals(dec["x0_ring"], count, 7)
    x1v = ring_vals(dec["x1_ring"], count, 7)
    descv = ring_vals(dec["desc_ring"], count, 7)
    ctxv = ring_vals(dec["ctx_ring"], count, 7)
    gates = dec["gates"]
    latest_desc = dec["desc_ring"][slot_of(count)] if count > 0 else 0
    latest_ctx = dec["ctx_ring"][slot_of(count)] if count > 0 else 0
    desc_bytes = [(latest_desc >> (8 * i)) & 0xFF for i in range(4)]
    gate_zero = [name for k, name in GATE_NAMES if gates[k] == 0]
    gate_le3f = [name for k, name in GATE_NAMES if 0 < gates[k] <= 0x3F]
    ctx_hist = Counter(ctxv)
    desc_hist = Counter(descv)

    refs = dict(count=count, idx=dec["idx"], x0=x0v, x1=x1v,
                desc_ring=descv, desc_hist=top(desc_hist),
                desc_bytes=desc_bytes, gates=gates,
                gate_zero=gate_zero, gate_le3f=gate_le3f,
                ctx_ring=ctxv, ctx_hist=top(ctx_hist),
                ctx_zero=sum(1 for v in ctxv if v == 0),
                ctx_nonzero=sum(1 for v in ctxv if v != 0),
                latest_desc=latest_desc, latest_ctx=latest_ctx)

    codes, flags = {}, {}
    if not installed:
        return dict(level="PROBE_NOT_INSTALLED", codes={}, flags=flags, refs=refs,
                    reasons=["!! live 门禁未全过：cave=%s hook=%s magic=%#x（期望 %#x）"
                             % (cave_ok, hook_ok, dec["magic"], MAGIC)],
                    conclusion="探针未完整安装（cave/hook live 门禁失败或 magic 不符）⇒ 本轮洞数据不可用；"
                               "先确认 stage/ARM/DONE 与电源周期")
    if count == 0:
        return dict(level="PROBE_NOT_TRIGGERED", codes={}, flags=flags, refs=refs,
                    reasons=["洞 magic=%#x 正确但 count=0：G2 调用点 0x89C438 本轮 0 次执行"
                             % dec["magic"]],
                    conclusion="G2 调用点未执行（monitor 0x89C0E0 未被调用 / 未到该直线路径）⇒ "
                               "无法判 G2 清 pas；先确认录制操作触发了 monitor（可与 v6.4 M 洞对照）")
    # ---- DESC 主判 ----
    codes["DESC_ZERO"] = all(b == 0 for b in desc_bytes)
    codes["DESC_NUM_GATE"] = (not codes["DESC_ZERO"]) and (bool(gate_zero) or bool(gate_le3f))
    codes["DESC_OK"] = (not codes["DESC_ZERO"]) and (not gate_zero) and (not gate_le3f)
    flags["DESC_BYTES_NONZERO"] = not codes["DESC_ZERO"]
    flags["GATE_HAS_ZERO"] = bool(gate_zero)
    flags["GATE_HAS_LE_0X3F"] = bool(gate_le3f)
    # ---- CTX_FLAGS ----
    codes["CTX_FLAGS"] = dict(zero=refs["ctx_zero"], nonzero=refs["ctx_nonzero"],
                              distinct=len(ctx_hist), top=refs["ctx_hist"],
                              latest=dec["ctx_ring"][slot_of(count)])
    flags["CTX_LATEST_ZERO"] = latest_ctx == 0
    flags["CTX_ALL_ZERO"] = refs["ctx_zero"] == len(ctxv) and len(ctxv) > 0

    # ---- 结论 ----
    if codes["DESC_ZERO"]:
        level = "DESC_ZERO"
        why = ("G2 入口 desc[0..3] 全 0 ⇒ G2 的按位清理会执行（desc[i]==0 ⇒ ctx+0x3C+i=0）"
               "⇒ **清 pas 的直接原因 = desc 字节为 0**，不是 G2 自行决定")
        if gate_zero:
            why += "；且数值门 %s = 0 ⇒ 与静态结论（几何门/`+0x8E` 门清 desc）一致" % ",".join(gate_zero)
        elif gate_le3f:
            why += "；数值门 %s ≤0x3F ⇒ 几何门清 desc（静态结论）" % ",".join(gate_le3f)
        else:
            why += "；数值门全非 0 ⇒ 与静态 §3.2 不一致，查 `+0x8E`/构建者现场"
        conclusion = why + "；根因在 desc 构建 0x89B560/0x7F26F0（drive 描述符 +0x8E / +0xA2/+0xB0 几何）"
    elif codes["DESC_NUM_GATE"]:
        level = "DESC_NUM_GATE"
        conclusion = ("desc[0..3] 非 0 但数值门 %s 为 0/≤0x3F ⇒ 现场与 0x7F26F0 静态路径不一致"
                      "（可能探针时机/构建者分支差异）；G2 本轮不清 pas"
                      % (gate_zero + gate_le3f))
    else:
        level = "DESC_OK"
        conclusion = ("G2 入口 desc[0..3] 全非 0 且数值门全非 0 ⇒ **G2 不会清 ctx+0x3C..0x3F**；"
                      "若 pas 仍为 0 ⇒ 在 G2 之前已 0（见 CTX_FLAGS）或 G2 之后另有清理者")
    # ctx 分布补充结论
    if flags["CTX_LATEST_ZERO"]:
        conclusion += "；ctx+0x3C 最新样本=0 ⇒ pas 在 G2 之前已为 0（E1/派发器侧，非 G2 清除）"
    else:
        conclusion += "；ctx+0x3C 最新样本非 0 ⇒ G2 不会清（desc 非 0 时），需查 G2 之后"
    reasons.append("G2 调用点执行 %d 次；idx=%d；最近槽=%d" % (count, dec["idx"], slot_of(count)))
    reasons.append("最新 desc[0..3] = %s（u32=0x%08X）；desc 历史分布 top=%s"
                   % (" ".join("%02x" % b for b in desc_bytes), latest_desc, refs["desc_hist"]))
    reasons.append("数值门最新：desc[8]=%#x desc[0x10]=%#x desc[0x18]=%#x desc[0x20]=%#x（zero=%s le3F=%s）"
                   % (gates["gate8"], gates["gate10"], gates["gate18"], gates["gate20"],
                      gate_zero, gate_le3f))
    reasons.append("ctx+0x3C %d 组样本：zero=%d nonzero=%d top=%s"
                   % (len(ctxv), refs["ctx_zero"], refs["ctx_nonzero"], refs["ctx_hist"]))
    reasons.append("x0(desc)=%s；x1(ctx)=%s"
                   % ([hex(v) for v in x0v], [hex(v) for v in x1v]))
    return dict(level=level, conclusion=conclusion, codes=codes, flags=flags, refs=refs,
                reasons=reasons)


# ================================================================ 自测
def _mk_raw(count=3, desc_w=None, ctx_w=None, gates=(0x44, 0x55, 0x66, 0x77),
            seed=0x1_16000000):
    raw = bytearray(HOLE_LEN)
    struct.pack_into("<III", raw, OFF["magic"], MAGIC, count, count & 7)
    desc_w = desc_w if desc_w is not None else [0x04030201] * count
    ctx_w = ctx_w if ctx_w is not None else [0x01010101] * count
    for k in range(count):
        s = (k + 1) & 7
        struct.pack_into("<Q", raw, OFF["x0_ring"] + 8 * s, seed)
        struct.pack_into("<Q", raw, OFF["x1_ring"] + 8 * s, seed + 0x10)
        struct.pack_into("<I", raw, OFF["desc_ring"] + 4 * s, desc_w[k % len(desc_w)])
        struct.pack_into("<I", raw, OFF["ctx_ring"] + 4 * s, ctx_w[k % len(ctx_w)])
    struct.pack_into("<IIII", raw, OFF["gate8"], *gates)
    return bytes(raw)


def self_test():
    print("=== read_v65.py 自测（离线）===")
    ok = fail = 0

    def ck(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
        print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))

    g = dict(cave=True, hook_H=True)
    # 1) 解码
    raw = _mk_raw(count=3)
    d = decode(raw)
    ck("解码 magic=0xDEDE / count=3 / idx=3", d["magic"] == MAGIC and d["count"] == 3 and d["idx"] == 3)
    ck("解码 desc ring 首槽=1、最新槽3=0x04030201",
       d["desc_ring"][1] == 0x04030201 and d["desc_ring"][3] == 0x04030201)
    ck("解码 gates = 44/55/66/77", list(d["gates"].values()) == [0x44, 0x55, 0x66, 0x77])
    # 2) ring 语义（count 先 ++ 再 idx=count&7；首写槽 1）
    ck("used_slots(count=3) = [(1,1),(2,2),(3,3)]", used_slots(3, 7) == [(1, 1), (2, 2), (3, 3)])
    ck("used_slots(count=9) 覆盖 8 槽", len(used_slots(9, 7)) == 8 and used_slots(9, 7)[-1] == (9, 1))
    # 3) DESC_OK
    j = judge(d, g)
    ck("DESC_OK：desc 非 0 且门非 0", j["codes"]["DESC_OK"] is True and j["level"] == "DESC_OK")
    ck("DESC_OK 且 ctx 非 0 ⇒ 结论含「G2 不会清」", "G2 不会清" in j["conclusion"])
    # 4) DESC_ZERO
    d0 = decode(_mk_raw(count=2, desc_w=[0], gates=(0, 0, 0, 0)))
    j0 = judge(d0, g)
    ck("DESC_ZERO：desc[0..3] 全 0", j0["codes"]["DESC_ZERO"] is True and j0["level"] == "DESC_ZERO")
    ck("DESC_ZERO 结论含「清 pas 的直接原因 = desc 字节为 0」",
       "清 pas 的直接原因" in j0["conclusion"] and "G2" in j0["conclusion"])
    ck("DESC_ZERO 且门=0 ⇒ 结论含几何/+0x8E 一致", "一致" in j0["conclusion"])
    # 5) DESC_NUM_GATE：desc 字节非 0 但门有 0
    dn = decode(_mk_raw(count=2, gates=(0x44, 0, 0x66, 0x77)))
    jn = judge(dn, g)
    ck("DESC_NUM_GATE：desc 非 0、门有 0", jn["codes"]["DESC_NUM_GATE"] is True
       and jn["level"] == "DESC_NUM_GATE" and jn["flags"]["GATE_HAS_ZERO"] is True)
    dn2 = decode(_mk_raw(count=2, gates=(0x44, 0x20, 0x66, 0x77)))
    jn2 = judge(dn2, g)
    ck("DESC_NUM_GATE：门 ≤0x3F 也算（静态几何门阈）",
       jn2["codes"]["DESC_NUM_GATE"] is True and jn2["flags"]["GATE_HAS_LE_0X3F"] is True)
    # 6) CTX_FLAGS 分布
    jc = judge(decode(_mk_raw(count=4, ctx_w=[0x01010101, 0, 0x02020202, 0])), g)
    cf = jc["codes"]["CTX_FLAGS"]
    ck("CTX_FLAGS 分布：zero=2 nonzero=2 distinct=3",
       cf["zero"] == 2 and cf["nonzero"] == 2 and cf["distinct"] == 3, str(cf))
    ck("CTX_FLAGS top 含 0x0（2 次）",
       any(t["value"] == "0x0" and t["count"] == 2 for t in cf["top"]))
    ck("CTX_LATEST_ZERO = True（第 4 次=0）", jc["flags"]["CTX_LATEST_ZERO"] is True)
    # 7) count=0 / magic 错 / 门禁失败
    jz = judge(decode(_mk_raw(count=0)), g)
    ck("count=0 ⇒ PROBE_NOT_TRIGGERED", jz["level"] == "PROBE_NOT_TRIGGERED")
    raw_bad = bytearray(_mk_raw(count=1))
    struct.pack_into("<I", raw_bad, 0, 0xDEAD)
    jb = judge(decode(bytes(raw_bad)), g)
    ck("magic 错 ⇒ PROBE_NOT_INSTALLED", jb["level"] == "PROBE_NOT_INSTALLED")
    jg = judge(decode(_mk_raw(count=1)), dict(cave=False, hook_H=True))
    ck("cave 门禁失败 ⇒ PROBE_NOT_INSTALLED", jg["level"] == "PROBE_NOT_INSTALLED")
    # 8) 常量
    ck("洞 magic 常量 = 0xDEDE", MAGIC == 0xDEDE)
    ck("洞布局偏移 = spec（0x1E40/0x1E80/0x1EC0/0x1EE0/0x1F00）",
       [OFF["x0_ring"], OFF["x1_ring"], OFF["desc_ring"], OFF["gate8"], OFF["ctx_ring"]]
       == [0x40, 0x80, 0xC0, 0xE0, 0x100])
    ck("live 允许集合：hook 含 stock 与本包",
       SITE["stock_le"] in SITE["live_ok"] and SITE["new_le"] in SITE["live_ok"])
    ck("站点原字常量 == 06fbff97（bl 0x89B050）", SITE["stock_le"] == "06fbff97")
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
    ap.add_argument("--label", default="", help="另存 read_v65_<label>.json")
    ap.add_argument("--raw", action="store_true", help="打印洞原始字节")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    a = ap.parse_args()
    if a.self_test:
        return self_test()

    import el3warm
    cam = el3warm.Cam(cap48=4000)
    cam.pace = 0.01
    snap = dict(label=a.label, version="v6.5")
    try:
        print("=== live 门禁（cave_v65 + hook_H + 上下文）===")
        gate = {}
        lv = live_rd(cam, CAVE_PA, len(CAVE), "cave")
        gate["cave"] = lv == CAVE
        print("  cave_v65  %#011x len %d: %s" % (CAVE_PA, len(CAVE),
              "OK" if gate["cave"] else "!! 非本包（stock 零或旧内容）"))
        lv = live_rd(cam, APP_PA + hx(SITE["file"]), 4, "hook_H")
        gate["hook_H"] = lv.hex() == SITE["new_le"]
        print("  hook_H    file 0x%06X: %s %s" % (hx(SITE["file"]), lv.hex(),
              "OK(本包 b)" if gate["hook_H"] else
              ("stock（未装）" if lv.hex() == SITE["stock_le"] else "!! 未知值")))
        for f, desc in CTX_NAMES.items():
            v = live_rd(cam, APP_PA + f, 4, "ctx_%x" % f)
            print("  上下文     file 0x%06X: %s（%s）" % (f, v.hex(), desc))

        print("\n=== 洞（PA %#x，0x1E00..0x1F20）===" % (HOLE_PA + H0))
        raw = live_rd(cam, HOLE_PA + H0, HOLE_LEN, "hole")
        if a.raw:
            print("  raw: %s" % raw.hex())
        dec = decode(raw)
        j = judge(dec, gate)
        r = j["refs"]
        print("  magic=%#06x count=%d idx=%d" % (dec["magic"], dec["count"], dec["idx"]))
        print("\n  --- 8 组样本（槽 k；首写槽 1，槽 0 要等第 8 次）---")
        written = {s for _, s in used_slots(dec["count"], 7)}
        for s in range(8):
            if s not in written:
                print("  [%d] （未写）" % s)
                continue
            desc_w = dec["desc_ring"][s]
            db = [(desc_w >> (8 * i)) & 0xFF for i in range(4)]
            print("  [%d] desc=%#x %s  x0=%#x x1=%#x  ctx+0x3C=%#x"
                  % (s, desc_w, " ".join("%02x" % b for b in db),
                     dec["x0_ring"][s], dec["x1_ring"][s], dec["ctx_ring"][s]))
        print("\n  --- 数值门（最新一组）---")
        for k, name in GATE_NAMES:
            print("  %s = %#x%s" % (name, dec["gates"][k],
                  "  !! 0（清除阈值以下）" if dec["gates"][k] == 0 else
                  ("  （≤0x3F，几何门会清）" if dec["gates"][k] <= 0x3F else "")))
        print("\n  --- 分布 ---")
        print("  desc[0..3] ring 分布: %s" % r["desc_hist"])
        print("  ctx+0x3C 分布: zero=%d nonzero=%d top=%s"
              % (r["ctx_zero"], r["ctx_nonzero"], r["ctx_hist"]))

        print("\n=== 判读码 ===")
        print("  DESC_ZERO     = %s" % j["codes"].get("DESC_ZERO"))
        print("  DESC_NUM_GATE = %s（gate_zero=%s gate_le3F=%s）"
              % (j["codes"].get("DESC_NUM_GATE"), r["gate_zero"], r["gate_le3f"]))
        print("  DESC_OK       = %s" % j["codes"].get("DESC_OK"))
        print("  CTX_FLAGS     = %s" % j["codes"].get("CTX_FLAGS"))
        print("\n=== 说明 ===")
        for x in j["reasons"]:
            print("  ·", x)
        print("\n★ 判定 = %s" % j["level"])
        print("  " + j["conclusion"])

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
        out = HERE / ("read_v65_%s.json" % a.label)
        out.write_text(json.dumps(snap, ensure_ascii=False, indent=1, default=str))
        print("\n已保存 %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

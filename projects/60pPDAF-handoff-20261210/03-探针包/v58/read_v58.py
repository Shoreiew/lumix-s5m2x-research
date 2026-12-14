#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v58.py -- v5.8「fill 函数前段门探针」判读：live 门禁 + 洞解码 + 自动判读

用法（仓库根执行；服务模式 2370，60p 录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v58/read_v58.py
  .venv-mac/bin/python work/s9port/probe/v58/read_v58.py --raw
  .venv-mac/bin/python work/s9port/probe/v58/read_v58.py --self-test   # 离线自测（不连相机）

live 门禁（全部只读）：
  合并 cave 区 PA 0x4_1CA38100 长 592B == cave_merged.bin（== 才说明已装）
  hook_p1..p5  5 个站点 PA ∈ {stock 原字, 本包 b}（==本包才算已装）

洞解码（PA 0x4_1A000000；分段读，共 ~241 帧 @0x48）：
  P1 0xA00 magic 0xC1C1 / 0xA04 count / 0xA40+idx*8 x19(msg) / 0xA80+idx*8 x20 / 0xAC0+idx*8 x21
  P2 0xB00 magic 0xC2C2 / 0xB04 count / 0xB40+idx*4 u32[msg+4]
  P3 0xC00 magic 0xC3C3 / 0xC04 count / 0xC40/0xC60/0xC80/0xCA0+idx*4 u32[msg+4/+0xC/+0x28/+0x40]
  P4 0xD00 magic 0xC4C4 / 0xD04 count / 0xD40+idx*8 x30 / 0xD80+idx*8 x0(仅范围) / 0xDC0+idx*4 w0
  P5 0xE00 magic 0xC5C5 / 0xE04 count / 0xE40+idx*8 x30(LR)

自动判读（规格判据）：
  P1>0 且 P3=0 ⇒ EARLY_RETURN_BEFORE_DISPATCH：fill 在 0xD4BBC0..0xD4BC7C 之间提前返回；
      再看 P2/P4/P5 次数定位：P2>0 ⇒ 已过 msg+4 读取；P4>0 ⇒ 经 0xD4BD00（返回 4；
      P4 的 w0=0 ⇒ bit12 清；w0=0x1000 ⇒ x1=[x20+8]==0）；P5>0 ⇒ 经 0xD4BD80（返回 2，msg+4==0）。
  P1>0 且 P3>0 ⇒ REACHED_TYPE_DISPATCH：前段门全过（若 v5.7 的 D hook 仍 0，看类型分派后）。
  P1=0 且其余全 0 ⇒ P1_NOT_RUN：thunk 未执行/未录制/未装，或早退在 0xD4BBB0 前置门（返回 1）。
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
META = json.loads((HERE / "build_v58.json").read_text())
CAVES = {k: (HERE / ("cave_%s.bin" % k)).read_bytes()
         for k in ("p1", "p2", "p3", "p4", "p5")}
MERGED = (HERE / "cave_merged.bin").read_bytes()


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE_PA = 0x4_1A000000

MERGED_PA = hx(META["cave_merged"]["pa"])
CAVE_PA = {k: hx(META["caves"][k]["pa"]) for k in ("p1", "p2", "p3", "p4", "p5")}
CAVE_LEN = {k: int(META["caves"][k]["len"]) for k in ("p1", "p2", "p3", "p4", "p5")}
HOOK_PA = {k: hx(META["hooks"][k]["site_pa"]) for k in ("p1", "p2", "p3", "p4", "p5")}
HOOK_STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in CAVES}
HOOK_NEW = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in CAVES}

# ---- 洞字段（与 build_v58.py 一致）----
D = dict(
    p1_magic=0xA00, p1_count=0xA04, p1_x19=0xA40, p1_x20=0xA80, p1_x21=0xAC0,
    p2_magic=0xB00, p2_count=0xB04, p2_msg4=0xB40,
    p3_magic=0xC00, p3_count=0xC04, p3_u4=0xC40, p3_uC=0xC60, p3_u28=0xC80, p3_u40=0xCA0,
    p4_magic=0xD00, p4_count=0xD04, p4_lr=0xD40, p4_x0=0xD80, p4_w0=0xDC0,
    p5_magic=0xE00, p5_count=0xE04, p5_lr=0xE40,
)
HOLE_BEGIN, HOLE_END = 0xA00, 0xF00
MAGIC = dict(p1=0xC1C1, p2=0xC2C2, p3=0xC3C3, p4=0xC4C4, p5=0xC5C5)
# 分段读：每段 ≤ ~0x100B（=64 帧 @0x48），总 ~216 帧
SEGMENTS = [
    (0xA00, 0xB00), (0xB00, 0xB60), (0xC00, 0xCC0), (0xD00, 0xDE0), (0xE00, 0xE60),
]


def _used(count):
    if not count:
        return []
    return sorted({h & 7 for h in range(max(1, count - 7), count + 1)})


def decode(raw):
    """raw: 洞 0xA00..0xF00（0x500B，未读段填 0）。"""
    def g4(off):
        return struct.unpack_from("<I", raw, off - HOLE_BEGIN)[0]

    def g8(off):
        return struct.unpack_from("<Q", raw, off - HOLE_BEGIN)[0]

    def u4(base, i):
        return g4(base + i * 4)

    def u8(base, i):
        return g8(base + i * 8)

    d = {}
    for k in ("p1", "p2", "p3", "p4", "p5"):
        d[k] = dict(magic=g4(D["%s_magic" % k]), count=g4(D["%s_count" % k]))
        d[k]["used"] = _used(d[k]["count"])
    d["p1"]["samples"] = [dict(i=i, used=i in d["p1"]["used"],
                               x19=u8(D["p1_x19"], i), x20=u8(D["p1_x20"], i),
                               x21=u8(D["p1_x21"], i)) for i in range(8)]
    d["p2"]["samples"] = [dict(i=i, used=i in d["p2"]["used"],
                               msg4=u4(D["p2_msg4"], i)) for i in range(8)]
    d["p3"]["samples"] = [dict(i=i, used=i in d["p3"]["used"],
                               u4=u4(D["p3_u4"], i), uC=u4(D["p3_uC"], i),
                               u28=u4(D["p3_u28"], i), u40=u4(D["p3_u40"], i))
                          for i in range(8)]
    d["p4"]["samples"] = [dict(i=i, used=i in d["p4"]["used"],
                               lr=u8(D["p4_lr"], i), x0=u8(D["p4_x0"], i),
                               w0=u4(D["p4_w0"], i)) for i in range(8)]
    d["p5"]["samples"] = [dict(i=i, used=i in d["p5"]["used"],
                               lr=u8(D["p5_lr"], i)) for i in range(8)]
    return d


def judge(d):
    out = dict(verdict=None, run={}, counts={}, samples={},
               p1=0, p2=0, p3=0, p4=0, p5=0,
               reached=dict(p1=False, p2=False, p3=False, p4=False, p5=False),
               p4_w0={}, reasons=[], next_step="", early_at=None)
    for k in ("p1", "p2", "p3", "p4", "p5"):
        run = d[k]["magic"] == MAGIC[k] and d[k]["count"] > 0
        out["run"][k] = run
        out["counts"][k] = d[k]["count"] if run else 0
        out["samples"][k] = [s for s in d[k]["samples"] if s["used"]]
        out["reached"][k] = run
    out["p1"], out["p2"], out["p3"] = (out["counts"]["p1"], out["counts"]["p2"],
                                       out["counts"]["p3"])
    out["p4"], out["p5"] = out["counts"]["p4"], out["counts"]["p5"]

    for k in ("p1", "p2", "p3", "p4", "p5"):
        if not out["run"][k]:
            out["reasons"].append("%s magic=%#x count=%d ⇒ 该站点未命中"
                                  % (k.upper(), d[k]["magic"], d[k]["count"]))

    if out["p1"] == 0:
        if any(out["counts"][k] for k in ("p2", "p3", "p4", "p5")):
            out["verdict"] = "INCONSISTENT_COUNTERS"
            out["reasons"].append("P2..P5 有命中但 P1=0 ⇒ 计数不一致（槽被旧残留/采样缺失），"
                                  "按各站点自身 magic 判读")
            out["next_step"] = "先确认 live 门禁 5 hook 均装；必要时重录一轮"
        else:
            out["verdict"] = "P1_NOT_RUN"
            out["reasons"].append(
                "P1=0 且 P2..P5 全 0 ⇒ fill 函数未达 0xD4BBC0（thunk 未执行/未录制/未装），"
                "或早退在前置门 0xD4BBB0（tst w0,#0xff ⇒ b.eq 0xD4BD6C / 返回 1）")
            out["next_step"] = ("先核对 live 门禁 hook_p1..p5 是否本包；再确认 60p 录制走视频 "
                                "capture monitor（v5.6 thunk 21 次/30s）；"
                                "若 hook 已装仍 0 ⇒ 早退在 0xD4BBB0 前置门（下一包补 P0 探针）")
        return out

    if out["p3"] > 0:
        out["verdict"] = "REACHED_TYPE_DISPATCH"
        out["reasons"].append(
            "P1=%d P3=%d ⇒ fill 到达 0xD4BC7C（类型分派前）；前段门（0xD4BBD8/0xD4BBE0/"
            "0xD4BBE8/0xD4BC00）全过" % (out["p1"], out["p3"]))
        p3s = out["samples"]["p3"]
        if p3s:
            out["reasons"].append("P3 样本 msg 字段：%s"
                                  % [(hex(s["u4"]), hex(s["uC"]), hex(s["u28"]), hex(s["u40"]))
                                     for s in p3s])
            nz = sum(1 for s in p3s if s["u4"])
            out["reasons"].append("  · msg+4 非 0 样本 %d/%d（0xD4BBE8 cbz 应通过）"
                                  % (nz, len(p3s)))
        out["next_step"] = ("前段门全过 ⇒ 若 v5.7 D hook(0xD4BCD0) 仍 0，早退/跳过在 P3 之后："
                            "看类型分派 cmp w0,#4（0xD4BC88）后的 b.eq/b.hi 分支与 0xD4BCBC "
                            "memcpy 入口；下一包在 0xD4BC88 后分支埋点")
        return out

    # P1>0 且 P3=0：早退在 0xD4BBC0..0xD4BC7C 之间
    out["verdict"] = "EARLY_RETURN_BEFORE_DISPATCH"
    loc = []
    if out["p2"] > 0:
        loc.append("P2=%d ⇒ 已过 0xD4BBE4（msg+4 被读，cbz w5 未触发返回）" % out["p2"])
    else:
        loc.append("P2=0 ⇒ 在 0xD4BBE4 之前就返回（0xD4BBD8 或 0xD4BBE0 ⇒ P4 路径；"
                   "若 P4=0 则为采样/路径异常）")
    if out["p4"] > 0:
        w0s = [s["w0"] for s in out["samples"]["p4"]]
        out["p4_w0"] = {hex(v): w0s.count(v) for v in set(w0s)}
        loc.append("P4=%d ⇒ 经 0xD4BD00 早退（路径返回 4）；w0 分布 %s"
                   "（0=0xD4BBD8 bit12 清来路；0x1000=0xD4BBE0 x1=[x20+8]==0 来路）"
                   % (out["p4"], out["p4_w0"]))
        out["early_at"] = "0xD4BD00"
    if out["p5"] > 0:
        loc.append("P5=%d ⇒ 经 0xD4BD80 早退（路径返回 2；msg+4==0 门）" % out["p5"])
        out["early_at"] = "0xD4BD80"
    if not out["p4"] and not out["p5"]:
        out["early_at"] = "0xD4BBC0..0xD4BBE4"
        loc.append("P4=P5=0 ⇒ 早退不在两早退路径 ⇒ 现场在 0xD4BBC0..0xD4BBE4 之间被改道"
                   "（重点 0xD4BBC4 的 ccmp 链/0xD4BBCC 指针读，需下一包 P1.x 补点）")
    out["reasons"].append("P1=%d > 0 且 P3=0 ⇒ fill 在 0xD4BBC0..0xD4BC7C 之间提前返回"
                          % out["p1"])
    out["reasons"].extend("  · " + s for s in loc)
    out["next_step"] = ("早退门定位：%s。下一步按 w0 分布确认具体前置门；"
                        "P1 样本 x19/x20/x21 可核对入口参数（msg/x2/x1）"
                        % (out["early_at"] or "未知"))
    return out


# ================================================================ 离线自测
def _mk(counts=None, samples=None):
    """合成洞 raw 0xA00..0xF00。counts: {k:n}；samples: {k: [dict]}（按写组 1..n）"""
    raw = bytearray(HOLE_END - HOLE_BEGIN)
    counts = counts or {}
    samples = samples or {}

    def w4(off, v):
        struct.pack_into("<I", raw, off - HOLE_BEGIN, v & 0xFFFFFFFF)

    def w8(off, v):
        struct.pack_into("<Q", raw, off - HOLE_BEGIN, v & 0xFFFFFFFFFFFFFFFF)

    for k, n in counts.items():
        w4(D["%s_magic" % k], MAGIC[k])
        w4(D["%s_count" % k], n)
        for h, s in enumerate(samples.get(k, []), 1):
            i = h & 7
            if k == "p1":
                w8(D["p1_x19"] + i * 8, s.get("x19", 0))
                w8(D["p1_x20"] + i * 8, s.get("x20", 0))
                w8(D["p1_x21"] + i * 8, s.get("x21", 0))
            elif k == "p2":
                w4(D["p2_msg4"] + i * 4, s.get("msg4", 0))
            elif k == "p3":
                w4(D["p3_u4"] + i * 4, s.get("u4", 0))
                w4(D["p3_uC"] + i * 4, s.get("uC", 0))
                w4(D["p3_u28"] + i * 4, s.get("u28", 0))
                w4(D["p3_u40"] + i * 4, s.get("u40", 0))
            elif k == "p4":
                w8(D["p4_lr"] + i * 8, s.get("lr", 0))
                w8(D["p4_x0"] + i * 8, s.get("x0", 0))
                w4(D["p4_w0"] + i * 4, s.get("w0", 0))
            elif k == "p5":
                w8(D["p5_lr"] + i * 8, s.get("lr", 0))
    return bytes(raw)


MSG = 0x1_16EA62D8
LR = 0x1_1D781BAC


def self_test():
    print("=== read_v58 离线自测（合成洞数据，不连相机）===")
    fail = 0

    def case(name, raw, want, extra=None):
        nonlocal fail
        j = judge(decode(raw))
        ok = j["verdict"] == want and (extra(j) if extra else True)
        print("  [%s] %s: verdict=%s（want %s）"
              % ("PASS" if ok else "FAIL", name, j["verdict"], want))
        if not ok:
            fail += 1
            print("        counts=%s" % j["counts"])
            for r in j["reasons"]:
                print("        ", r)
        return j

    # 1) 全零 ⇒ P1_NOT_RUN
    case("全零", _mk(), "P1_NOT_RUN")
    # 2) P1 only ⇒ 早退在 0xD4BBC0..0xD4BBE4
    j = case("P1 命中、P2/P3/P4/P5=0", _mk({"p1": 3}),
             "EARLY_RETURN_BEFORE_DISPATCH",
             lambda j: j["early_at"] == "0xD4BBC0..0xD4BBE4")
    # 3) P1+P2+P4(w0=0) ⇒ 0xD4BD00 早退、bit12 清
    j = case("P1/P2/P4(w0=0)", _mk({"p1": 5, "p2": 5, "p4": 5},
                                   {"p1": [{"x19": MSG, "x20": 2, "x21": 3}] * 5,
                                    "p2": [{"msg4": 0x20450291}] * 5,
                                    "p4": [{"lr": LR, "w0": 0}] * 5}),
             "EARLY_RETURN_BEFORE_DISPATCH",
             lambda j: j["early_at"] == "0xD4BD00" and j["p4_w0"].get("0x0") == 5)
    # 4) P1+P2+P5 ⇒ 0xD4BD80 早退（返回 2 路径）
    j = case("P1/P2/P5", _mk({"p1": 2, "p2": 2, "p5": 2},
                             {"p1": [{"x19": MSG}] * 2, "p2": [{"msg4": 0x20450291}] * 2,
                              "p5": [{"lr": LR}] * 2}),
             "EARLY_RETURN_BEFORE_DISPATCH", lambda j: j["early_at"] == "0xD4BD80")
    # 5) P1+P3 ⇒ REACHED_TYPE_DISPATCH
    j = case("P1/P2/P3", _mk({"p1": 4, "p2": 4, "p3": 4},
                             {"p1": [{"x19": MSG}] * 4, "p2": [{"msg4": 0x20450291}] * 4,
                              "p3": [{"u4": 0x20450291, "uC": 1, "u28": 0x1000,
                                      "u40": 0x1000}] * 4}),
             "REACHED_TYPE_DISPATCH",
             lambda j: j["p3"] == 4 and len(j["samples"]["p3"]) == 4)
    # 6) count 轮转：P1 count=9 ⇒ used 8 组
    j = judge(decode(_mk({"p1": 9}, {"p1": [{"x19": MSG}] * 9})))
    ok = j["samples"]["p1"] and len(j["samples"]["p1"]) == 8 and j["counts"]["p1"] == 9
    print("  [%s] count=9 ⇒ P1 覆盖 8 组样本" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # 7) 计数不一致保护
    j = case("P2 有命中但 P1=0（旧残留）", _mk({"p2": 2}), "INCONSISTENT_COUNTERS")
    # 8) 段读覆盖：SEGMENTS 必须覆盖全部已写字段
    fields = [v for v in D.values()]
    covered = all(any(lo <= off < hi for lo, hi in SEGMENTS) for off in fields)
    print("  [%s] 分段读覆盖全部字段（%d 段）" % ("PASS" if covered else "FAIL", len(SEGMENTS)))
    fail += 0 if covered else 1
    print("=== 自测 %s（%d 失败）===" % ("PASS" if not fail else "FAIL", fail))
    return 1 if fail else 0


# ================================================================ live 判读
def _read_hole(rd, c):
    """按 SEGMENTS 读洞，返回 0xA00..0xF00 的 raw（未读段 0）。"""
    raw = bytearray(HOLE_END - HOLE_BEGIN)
    for lo, hi in SEGMENTS:
        seg = rd(c, HOLE_PA + lo, hi - lo, "hole_%#x" % lo)
        raw[lo - HOLE_BEGIN:hi - HOLE_BEGIN] = seg
    return bytes(raw)


def _read_hole_subprocess():
    """独立进程读洞（0x48 帧预算按调用重新计数；~216 帧/新会话）。"""
    import subprocess
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="v58hole_", suffix=".hex")
    Path(tmp).write_text("")
    try:
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--read-hole", tmp],
                           capture_output=True, text=True)
        print(r.stdout.rstrip())
        if r.returncode != 0:
            print(r.stderr.rstrip())
            raise SystemExit("洞读子进程失败（USB/会话问题；可改 --inline 单会话试）")
        hexs = Path(tmp).read_text().strip()
        if not hexs:
            raise SystemExit("洞读子进程无数据")
        return bytes.fromhex(hexs)
    finally:
        try:
            Path(tmp).unlink()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--inline", action="store_true",
                    help="单进程读洞（~369 帧，可能触 0x48 会话预算；默认拆子进程）")
    ap.add_argument("--read-hole", metavar="PATH", default=None,
                    help=argparse.SUPPRESS)  # 内部：子进程读洞并写 hex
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

    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        if args.read_hole:            # 子进程模式：只读洞（新会话 ~216 帧）
            Path(args.read_hole).write_text(_read_hole(rd, c).hex())
            print("洞读完成：%d B（%d 段）" % (HOLE_END - HOLE_BEGIN, len(SEGMENTS)))
            return 0
        print("=== live 门禁（1 合并 cave / 5 hook，全部只读）===")
        gate = {}
        # 合并 cave 全量核对（148 帧）——比逐 cave 头尾更严格
        mlive = rd(c, MERGED_PA, len(MERGED), "cave_merged")
        gate["merged"] = mlive == MERGED
        print("  cave_merged %#011x file %#06x len %3d: %s"
              % (MERGED_PA, hx(META["cave_merged"]["file"]), len(MERGED),
                 "OK(cave_merged.bin)" if gate["merged"] else
                 ("stock（未装）" if not any(mlive) else "!! 非本包")))
        for k in ("p1", "p2", "p3", "p4", "p5"):
            hl = rd(c, HOOK_PA[k], 4, "hook_%s" % k)
            gate["hook_%s" % k] = hl == HOOK_NEW[k]
            gate["hook_%s_stock" % k] = hl == HOOK_STOCK[k]
            print("  hook_%-2s file %#08x: %s %s"
                  % (k, hx(META["hooks"][k]["file"]), hl.hex(),
                     "OK(本包 b)" if gate["hook_%s" % k] else
                     ("stock（未装）" if gate["hook_%s_stock" % k] else "!! 未知值")))
        installed = all(gate["hook_%s" % k] for k in CAVE_PA)
        print("  门禁 => %s（installed=%s cave=%s）"
              % ("ALL PASS" if installed and gate["merged"] else "FAIL（hook/cave 未装或未知）",
                 installed, gate["merged"]))

        # ---------------- 洞分段读 ----------------
        if args.inline:
            raw = _read_hole(rd, c)
        else:
            # 独立进程读洞：门禁 ~153 帧 + 洞 ~216 帧分两个 0x48 会话
            c.close()
            c = None
            raw = _read_hole_subprocess()
        if args.raw:
            print("\nraw hole %#x..%#x: %s" % (HOLE_BEGIN, HOLE_END, raw.hex()))
        d = decode(raw)

        print("\n=== 洞样本（PA %#x，读 0xA00..0xE60 分段 %d 段）==="
              % (HOLE_PA, len(SEGMENTS)))
        for k in ("p1", "p2", "p3", "p4", "p5"):
            print("  [%s] magic=%#x(期望 %#x) count=%d 覆盖槽=%s"
                  % (k.upper(), d[k]["magic"], MAGIC[k], d[k]["count"],
                     d[k]["used"]))
            for s in d[k]["samples"]:
                if not s["used"]:
                    continue
                if k == "p1":
                    print("      i=%d x19=%#x x20=%#x x21=%#x"
                          % (s["i"], s["x19"], s["x20"], s["x21"]))
                elif k == "p2":
                    print("      i=%d u32[msg+4]=%#x" % (s["i"], s["msg4"]))
                elif k == "p3":
                    print("      i=%d u32[msg+4]=%#x +0xC=%#x +0x28=%#x +0x40=%#x"
                          % (s["i"], s["u4"], s["uC"], s["u28"], s["u40"]))
                elif k == "p4":
                    print("      i=%d x30=%#x x0=%#x w0=%#x"
                          % (s["i"], s["lr"], s["x0"], s["w0"]))
                elif k == "p5":
                    print("      i=%d x30=%#x" % (s["i"], s["lr"]))

        j = judge(d)
        print("\n=== 判读 ===")
        print("  命中次数：P1=%d P2=%d P3=%d P4=%d P5=%d"
              % (j["p1"], j["p2"], j["p3"], j["p4"], j["p5"]))
        print("  verdict: %s" % j["verdict"])
        for r in j["reasons"]:
            print("   ", r)
        print("  next_step:", j["next_step"])

        # 规格主判据
        if j["p1"] > 0 and j["p3"] == 0:
            print("\n  ★ 规格判据：P1>0 且 P3=0 ⇒ 在 0xD4BBC0..0xD4BC7C 之间早退")
            if j["p2"]:
                print("            P2=%d：已过 msg+4 读取门" % j["p2"])
            if j["p4"]:
                print("            P4=%d：经 0xD4BD00（返回 4）w0 分布 %s"
                      % (j["p4"], j["p4_w0"]))
            if j["p5"]:
                print("            P5=%d：经 0xD4BD80（返回 2）" % j["p5"])
        elif j["p1"] > 0 and j["p3"] > 0:
            print("\n  ★ 规格判据：P1>0 且 P3>0 ⇒ 已到达类型分派（前段门全过）")
        elif not any((j["p1"], j["p2"], j["p3"], j["p4"], j["p5"])):
            print("\n  ★ 规格判据：P1..P5 全 0 ⇒ fill 前段未执行（或早退在 0xD4BBB0 前置门）")
        return 0
    finally:
        if c is not None:
            try:
                c.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())

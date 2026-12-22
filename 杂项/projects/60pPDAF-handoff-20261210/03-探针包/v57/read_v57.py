#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v57.py -- v5.7「填充目标/时序探针」判读：live 门禁 + 洞解码 + 自动判读

用法（仓库根执行；服务模式 2370，60p 录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v57/read_v57.py
  .venv-mac/bin/python work/s9port/probe/v57/read_v57.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v57/read_v57.py --self-test   # 离线自测

live 门禁（全部只读）：
  cave_d/cave_e   file 0x1F80/0x2040 PA 0x4_1CA37F80/0x4_1CA38040 == cave_*.bin（== 才说明已装）
  hook_d/hook_e   file 0xD4BCD0/0xD3B514 PA 0x4_1D781CD0/0x4_1D771514 ∈ {stock, 本包 b}（==本包才算装）
  h1v3 / E1 / E2  前序包只读核对（与 v5.6 完全相同；m7_payload.bin 存在才核对）

洞解码（PA 0x4_1A000000，读 0x800..0xA00）：
  D 填充写者 memcpy 之后：0x800 magic 0xBDBD / 0x804 count / 0x840+idx*8 x22 /
    0x880+idx*8 u64[VA 0x1_1D7820F8]（池全局指针）/ 0x8C0+idx*4 u32[x22] /
    0x8E0+idx*4 u32[x22+4] / 0x900+idx*4 u32[x22+0x1C68] / 0x920+idx*4 u32[x22+0x1C6C]
  E Begin memset 之前：0x940 magic 0xBEBE / 0x944 count / 0x980+idx*8 x23 /
    0x9C0+idx*4 u32[x23+0x1C6C]（★memset 前门值）/ 0x9E0+idx*4 u32[x23+0xC98]

自动判读：
  FILL_NOT_RUN            : D magic/count 无效 ⇒ 填充写者未执行/未录制
  FILL_DEST_POOL          : 每个 D 样本 x22 的池归属（cmd2 池窗口 0x1_17B74000..0x1_17B80000）
  POOL_MATCH / POOL_DIFFER: D 有样本: x22 是否落在 End 消费的 cmd2 池（0x1_17B74398+n*0x22B8）
  WIPE_BY_MEMSET          : E 有样本 u32[x23+0x1C6C]≠0 ⇒ 填充先写过该 record，Begin memset 后清
  NOT_WIPE                : E 样本全 0
  FILL_WRITTEN_THEN_WIPED : POOL_MATCH + WIPE_BY_MEMSET（★时序解释：填充先于 Begin memset）
  FILL_WRITTEN_NOT_WIPED  : POOL_MATCH + NOT_WIPE（同池但 Begin 现场未见，查 End 记录身份）
  FILL_DEST_DIFFER_POOL   : POOL_DIFFER（填充写别的池 ⇒ End 记录永远 0）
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
META = json.loads((HERE / "build_v57.json").read_text())
CAVE = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("d", "e")}

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE_PA = 0x4_1A000000

CV = {k: int(META["caves"][k]["va"], 16) if isinstance(META["caves"][k]["va"], str)
      else int(META["caves"][k]["va"]) for k in ("d", "e")}
CAVE_PA = {k: int(META["caves"][k]["pa"], 16) if isinstance(META["caves"][k]["pa"], str)
           else int(META["caves"][k]["pa"]) for k in ("d", "e")}
HOOK_PA = {k: int(META["hooks"][k]["site_pa"], 16)
           if isinstance(META["hooks"][k]["site_pa"], str)
           else int(META["hooks"][k]["site_pa"]) for k in ("d", "e")}
HOOK_STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in ("d", "e")}
HOOK_NEW = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in ("d", "e")}

# ---- 判读常量（与 build_v57.py 一致）----
CMD2 = dict(base=0x1_17B74398, step=0x22B8, slots=5,
            win=(0x1_17B74000, 0x1_17B80000))
MAGIC = dict(d=0xBDBD, e=0xBEBE)
D = dict(d_magic=0x800, d_count=0x804,
         d_x22=0x840, d_glob=0x880,
         d_u0=0x8C0, d_u4=0x8E0, d_u1c68=0x900, d_u1c6c=0x920,
         e_magic=0x940, e_count=0x944,
         e_x23=0x980, e_gate=0x9C0, e_c98=0x9E0,
         begin=0x800, end=0xA00)

# ---- 前序包只读门禁（与 v5.5/v5.6 相同，不写）----
M7 = ROOT / "work" / "mode7"
SDM10 = dict(file=0x20C3F60, len=192)
H1V3_FOUR = [
    dict(name="map[10]", file=0x20BADD2, len=1, payload_off=192),
    dict(name="TG(10,5994)", file=0x20BDB4C, len=4, payload_off=193),
    dict(name="VdOut[10]", file=0x20BB438, len=44, payload_off=197),
    dict(name="T0[46]", file=0x209E8C8, len=4, payload_off=241),
]
E1 = dict(file=0x89F834, stock="60260034", new="1f2003d5")
E2 = dict(file=0x89BFF0, stock="22144038", new="22008052")


# ================================================================ 解码 / 判读
def _used(count):
    if not count:
        return []
    return sorted({h & 7 for h in range(max(1, count - 7), count + 1)})


def pool_class(ptr):
    """返回 (label, slot)；slot = n if ptr == base+n*step 且 n<5，否则 None。"""
    if not ptr:
        return "NULL", None
    if CMD2["win"][0] <= ptr < CMD2["win"][1]:
        off = ptr - CMD2["base"]
        if off >= 0 and off % CMD2["step"] == 0 and off // CMD2["step"] < CMD2["slots"]:
            return "cmd2", off // CMD2["step"]
        return "cmd2_window", None
    return "other", None


def implied_idx(x22, glob):
    """写者语义 x22 = glob + w1*0x22B8 ⇒ 反推 w1（不整除返回 None）。"""
    if not x22 or not glob or x22 < glob:
        return None
    d = x22 - glob
    if d % CMD2["step"]:
        return None
    return d // CMD2["step"]


def decode(raw):
    """raw: 洞 0x800..0xA00（0x200B）。"""
    def g4(off):
        return struct.unpack_from("<I", raw, off - D["begin"])[0]

    def g8(off):
        return struct.unpack_from("<Q", raw, off - D["begin"])[0]

    def u4(base, i):
        return g4(base + i * 4)

    def u8(base, i):
        return g8(base + i * 8)

    d = dict(d=dict(magic=g4(D["d_magic"]), count=g4(D["d_count"])),
             e=dict(magic=g4(D["e_magic"]), count=g4(D["e_count"])))
    d["d"]["used"] = _used(d["d"]["count"])
    d["e"]["used"] = _used(d["e"]["count"])
    d["d"]["samples"] = [dict(i=i, used=i in d["d"]["used"],
                              x22=u8(D["d_x22"], i), glob=u8(D["d_glob"], i),
                              u0=u4(D["d_u0"], i), u4=u4(D["d_u4"], i),
                              u1c68=u4(D["d_u1c68"], i), u1c6c=u4(D["d_u1c6c"], i))
                         for i in range(8)]
    d["e"]["samples"] = [dict(i=i, used=i in d["e"]["used"],
                              x23=u8(D["e_x23"], i), gate=u4(D["e_gate"], i),
                              c98=u4(D["e_c98"], i)) for i in range(8)]
    return d


def judge(d):
    out = dict(verdict=None, fill="FILL_NOT_RUN", fill_run=False,
               pool="POOL_UNKNOWN", pooll="POOL_UNKNOWN", wipe="WIPE_UNKNOWN",
               pool_match=None, wipe_by_memset=None,
               d_x22=[], d_glob=[], d_u1c6c=[], e_x23=[], e_gate=[],
               reasons=[], next_step="")
    dd, ee = d["d"], d["e"]
    out["fill_run"] = (dd["magic"] == MAGIC["d"] and dd["count"] > 0)
    out["fill"] = "FILL_RUN" if out["fill_run"] else "FILL_NOT_RUN"
    ds = [s for s in dd["samples"] if s["used"]]
    es = [s for s in ee["samples"] if s["used"]]
    out["d_x22"] = [s["x22"] for s in ds]
    out["d_glob"] = [s["glob"] for s in ds]
    out["d_u1c6c"] = [s["u1c6c"] for s in ds]
    out["e_x23"] = [s["x23"] for s in es]
    out["e_gate"] = [s["gate"] for s in es]

    # ---- D：填充目标池归属（★①）----
    if not out["fill_run"]:
        out["verdict"] = "FILL_NOT_RUN"
        out["reasons"].append("D magic=%#x count=%d ⇒ 填充写者站点(0xD4BCD0)未命中"
                              "（写者未执行/未录制/未装）" % (dd["magic"], dd["count"]))
        out["next_step"] = ("先看 live 门禁 hook_d 是否本包；再确认 60p 录制确实走视频 capture "
                            "monitor（v5.6 曾 21 次/30s）；若 hook 已装仍 0 ⇒ 填充链未执行")
    else:
        cls = [pool_class(s["x22"]) for s in ds]
        out["pooll"] = cls
        out["pool_match"] = any(c[0].startswith("cmd2") for c in cls)
        out["pool"] = "POOL_MATCH" if out["pool_match"] else "POOL_DIFFER"
        out["reasons"].append("D 命中 %d 次：x22 池归属 %s" %
                              (dd["count"],
                               [(hex(s["x22"]), c[0], c[1]) for s, c in zip(ds, cls)]))
        # 写者语义反推 idx / 与全局指针一致性
        for s in ds:
            ii = implied_idx(s["x22"], s["glob"])
            out["reasons"].append(
                "  · 样本%d: x22=%#x global=%#x ⇒ w1(反推)=%s；u32[+0x1C68]=%#x u32[+0x1C6C]=%#x"
                % (s["i"], s["x22"], s["glob"], ii, s["u1c68"], s["u1c6c"]))
        if all(s["u1c6c"] == 0 for s in ds):
            out["reasons"].append("  !! D 样本 u32[x22+0x1C6C] 全 0（与 v5.6 msg+4 非 0 矛盾，查写者路径）")

    # ---- E：Begin memset 前门值（★②）----
    if ee["magic"] != MAGIC["e"] or ee["count"] == 0:
        out["wipe"] = "WIPE_UNKNOWN"
        out["reasons"].append("E magic=%#x count=%d ⇒ Begin memset 站点(0xD3B514)未命中"
                              "（Begin 未执行/未装/命中的是别的 cmd 路径）"
                              % (ee["magic"], ee["count"]))
    else:
        out["wipe_by_memset"] = any(s["gate"] != 0 for s in es)
        out["wipe"] = "WIPE_BY_MEMSET" if out["wipe_by_memset"] else "NOT_WIPE"
        out["reasons"].append(
            "E 命中 %d 次：u32[x23+0x1C6C]（memset 前）%s"
            % (ee["count"], [hex(s["gate"]) for s in es]))
        e_cls = [(hex(s["x23"]), pool_class(s["x23"])[0], pool_class(s["x23"])[1])
                 for s in es]
        out["reasons"].append("  · E record x23 池归属 %s" % e_cls)
        x22set = {s["x22"] for s in ds}
        same = sorted({s["x23"] for s in es if s["x23"] in x22set})
        if same:
            out["reasons"].append("  · ★E 的 record 与 D 的 x22 重叠 %s ⇒ 同一批记录"
                                  % [hex(v) for v in same])

    # ---- 组合判定 ----
    if out["fill_run"]:
        pool_ok = out["pool"] == "POOL_MATCH"
        wipe = out["wipe_by_memset"]
        if pool_ok and wipe:
            out["verdict"] = "FILL_WRITTEN_THEN_WIPED"
            out["next_step"] = ("填充先写到 cmd2 池记录、Begin memset 随后清掉 +0x1C6C ⇒ "
                                "End 永远看到 0。下一步：查填充与 Begin 的时序（哪个 cmd 先下发）"
                                "与 End 记录的复用代数；解法方向=在 memset 后重填/让填充针对新记录")
        elif pool_ok and wipe is False:
            out["verdict"] = "FILL_WRITTEN_NOT_WIPED"
            out["next_step"] = ("填充写 cmd2 池、Begin 现场也未见门值 ⇒ 两者记录身份/时序都不交叉；"
                                "查 End 的 record 精确身份（cmd2 槽 n）与 D 的 w1 反推 idx 是否一致")
        elif pool_ok and wipe is None:
            out["verdict"] = "POOL_MATCH"
            out["next_step"] = "E 站点未命中/未装，无法判 WIPE；补录制触发或看 live 门禁"
        else:
            out["verdict"] = "FILL_DEST_DIFFER_POOL"
            out["next_step"] = ("填充 x22 不在 End 消费的 cmd2 池 ⇒ End 记录永远 0。"
                                "下一步：比 x22 反推 w1 与 cmd2 槽号；查 5 条 cmd2 记录由哪条路径填充")
            if wipe:
                out["reasons"].append("  !! 但 E 的 Begin record 见非 0 门值（WIPE_BY_MEMSET）⇒ "
                                      "填充又写过 Begin 记录：两条池/时序均存在，按证据并列报告")
    return out


# ================================================================ 离线自测
def _mk(dcount=0, dsamples=(), ecount=0, esamples=()):
    """合成洞 raw 0x800..0xA00。
    dsamples: [(x22, glob, u0, u4, u1c68, u1c6c)]
    esamples: [(x23, gate, c98)]"""
    raw = bytearray(D["end"] - D["begin"])

    def w4(off, v):
        struct.pack_into("<I", raw, off - D["begin"], v & 0xFFFFFFFF)

    def w8(off, v):
        struct.pack_into("<Q", raw, off - D["begin"], v & 0xFFFFFFFFFFFFFFFF)

    if dcount:
        w4(D["d_magic"], MAGIC["d"])
        w4(D["d_count"], dcount)
        for h, vals in enumerate(dsamples, 1):
            i = h & 7
            w8(D["d_x22"] + i * 8, vals[0])
            w8(D["d_glob"] + i * 8, vals[1])
            w4(D["d_u0"] + i * 4, vals[2])
            w4(D["d_u4"] + i * 4, vals[3])
            w4(D["d_u1c68"] + i * 4, vals[4])
            w4(D["d_u1c6c"] + i * 4, vals[5])
    if ecount:
        w4(D["e_magic"], MAGIC["e"])
        w4(D["e_count"], ecount)
        for h, vals in enumerate(esamples, 1):
            i = h & 7
            w8(D["e_x23"] + i * 8, vals[0])
            w4(D["e_gate"] + i * 4, vals[1])
            w4(D["e_c98"] + i * 4, vals[2])
    return bytes(raw)


REC = CMD2["base"]
REC2 = CMD2["base"] + 2 * CMD2["step"]
GLOB = 0x1_17B74000
OTHER = 0x1_16E64000


def self_test():
    print("=== read_v57 离线自测（合成洞数据，不连相机）===")
    cases = [
        # 1) 全零 ⇒ FILL_NOT_RUN
        ("FILL_NOT_RUN", _mk()),
        # 2) D 写进 cmd2 池 + E memset 前门值非 0 ⇒ FILL_WRITTEN_THEN_WIPED
        ("FILL_WRITTEN_THEN_WIPED",
         _mk(dcount=2, dsamples=[(REC + 0x1000, GLOB, 0xAABBCCDD, 0x11223344,
                                  0x55667788, 0x20450291),
                                 (REC2, GLOB, 1, 2, 3, 0x20450292)],
             ecount=2, esamples=[(REC + 0x1000, 0x20450291, 0x11),
                                 (REC2, 0, 0)])),
        # 3) D 写别的池 ⇒ FILL_DEST_DIFFER_POOL / POOL_DIFFER
        ("FILL_DEST_DIFFER_POOL",
         _mk(dcount=1, dsamples=[(OTHER, GLOB, 1, 2, 3, 0x20450291)],
             ecount=1, esamples=[(REC, 0, 0)])),
        # 4) D 在 cmd2 池 + E 全 0 ⇒ FILL_WRITTEN_NOT_WIPED
        ("FILL_WRITTEN_NOT_WIPED",
         _mk(dcount=1, dsamples=[(REC, GLOB, 1, 2, 3, 0x20450291)],
             ecount=1, esamples=[(REC, 0, 0)])),
    ]
    fail = 0
    for i, (want, raw) in enumerate(cases, 1):
        j = judge(decode(raw))
        ok = j["verdict"] == want
        print("  [%s] case%d: verdict=%s（want %s）"
              % ("PASS" if ok else "FAIL", i, j["verdict"], want))
        if not ok:
            fail += 1
            for r in j["reasons"]:
                print("        ", r)
    # 细节断言
    j = judge(decode(cases[1][1]))
    ok = j["pool"] == "POOL_MATCH" and j["wipe"] == "WIPE_BY_MEMSET" and \
        j["d_u1c6c"] == [0x20450291, 0x20450292]
    print("  [%s] POOL_MATCH + WIPE_BY_MEMSET + D 门值原样解码" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    j = judge(decode(cases[2][1]))
    ok = j["pool"] == "POOL_DIFFER" and j["verdict"] == "FILL_DEST_DIFFER_POOL"
    print("  [%s] x22 不在 cmd2 池 ⇒ POOL_DIFFER" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # pool_class 语义
    ok = pool_class(REC) == ("cmd2", 0) and pool_class(REC2) == ("cmd2", 2) and \
        pool_class(REC + 0x1000) == ("cmd2_window", None) and \
        pool_class(OTHER) == ("other", None) and pool_class(0) == ("NULL", None)
    print("  [%s] pool_class：槽 0/2、窗口内非槽、池外、NULL" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # implied_idx 反推
    ok = implied_idx(GLOB + 3 * CMD2["step"], GLOB) == 3 and \
        implied_idx(GLOB + 7, GLOB) is None and implied_idx(0, GLOB) is None
    print("  [%s] implied_idx 反推 w1（整除/不整除/空）" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # 槽轮转
    d = decode(_mk(dcount=9, dsamples=[(REC, GLOB, 0, 0, 0, 0)] * 9))
    d1 = decode(_mk(dcount=1, dsamples=[(REC, GLOB, 0, 0, 0, 0)]))
    ok = d["d"]["used"] == list(range(8)) and d1["d"]["used"] == [1]
    print("  [%s] 槽映射：count=9→8 组 / count=1→[1]" % ("PASS" if ok else "FAIL"))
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

    payload = (M7 / "m7_payload.bin").read_bytes() if (M7 / "m7_payload.bin").exists() else b""
    snap = dict(label=args.label)
    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    try:
        print("=== live 门禁（v5.7：2 cave / 2 hook / h1v3 / E1 / E2，全部只读）===")
        gate = {}
        for k in ("d", "e"):
            live = rd(c, CAVE_PA[k], len(CAVE[k]), "cave_%s" % k)
            gate["cave_%s" % k] = live == CAVE[k]
            print("  cave_%-2s %#011x file %#06x len %3d: %s"
                  % (k, CAVE_PA[k], int(META["caves"][k]["file"]), len(CAVE[k]),
                     "OK(cave_%s.bin)" % k if gate["cave_%s" % k] else "!! 非本包"))
        for k in ("d", "e"):
            live = rd(c, HOOK_PA[k], 4, "hook_%s" % k)
            gate["hook_%s" % k] = live == HOOK_NEW[k]
            gate["hook_%s_stock" % k] = live == HOOK_STOCK[k]
            print("  hook_%-2s file %#08x: %s %s"
                  % (k, int(META["hooks"][k]["file"]), live.hex(),
                     "OK(本包 b)" if gate["hook_%s" % k] else
                     ("stock（未装）" if gate["hook_%s_stock" % k] else "!! 未知值")))
        # h1v3 / E1 / E2（只读核对）
        sdm = rd(c, APP_PA + SDM10["file"], SDM10["len"], "SDM10")
        sdm_ok = bool(payload) and sdm == payload[0:SDM10["len"]]
        four_ok = bool(payload)
        for seg in H1V3_FOUR:
            want = payload[seg["payload_off"]:seg["payload_off"] + seg["len"]] if payload else b""
            four_ok &= bool(want) and rd(c, APP_PA + seg["file"], seg["len"], seg["name"]) == want
        gate["h1v3"] = sdm_ok and four_ok
        print("  h1v3   SDM10 192B: %s（+0x8E=%#x）；四段 %s"
              % ("OK" if sdm_ok else "!!", sdm[0x8E] if len(sdm) > 0x8E else -1,
                 "ALL OK" if four_ok else "FAIL"))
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
        gate["installed"] = all(gate["hook_%s" % k] for k in ("d", "e"))
        gate["caves_ok"] = all(gate["cave_%s" % k] for k in ("d", "e"))
        gate["all"] = gate["installed"]
        print("  门禁 => %s（installed=%s caves=%s h1v3=%s E1=%s E2=%s）"
              % ("ALL PASS" if gate["all"] else "FAIL（hook 未装/未知）",
                 gate["installed"], gate["caves_ok"], gate["h1v3"], gate["e1"], gate["e2"]))

        # ---------------- 洞解码 ----------------
        raw = rd(c, HOLE_PA + D["begin"], D["end"] - D["begin"], "hole")
        if args.raw:
            print("\nraw hole %#x..%#x: %s" % (D["begin"], D["end"], raw.hex()))
        d = decode(raw)
        print("\n=== 洞样本（PA %#x，读 %#x..%#x）===" % (HOLE_PA, D["begin"], D["end"]))
        print("  [D 填充写者 memcpy 之后 file 0xD4BCD0] magic=%#x（%s） count=%d 覆盖槽=%s"
              % (d["d"]["magic"], "OK" if d["d"]["magic"] == MAGIC["d"] else "未执行",
                 d["d"]["count"], d["d"]["used"]))
        print("  [E Begin memset 之前 file 0xD3B514] magic=%#x（%s） count=%d 覆盖槽=%s"
              % (d["e"]["magic"], "OK" if d["e"]["magic"] == MAGIC["e"] else "未执行",
                 d["e"]["count"], d["e"]["used"]))
        print("\n  D) 填充目标记录样本（0x800 区）：")
        print("     %-3s %-18s %-18s %-12s %-12s %-12s %-12s %s"
              % ("组", "x22(目标记录)", "池全局指针", "u32[x22]", "u32[+4]",
                 "u32[+1C68]", "u32[+1C6C]", "池归属"))
        for s in d["d"]["samples"]:
            if not s["used"]:
                continue
            cls, slot = pool_class(s["x22"])
            print("     %-3d %-18s %-18s %#-10x %#-10x %#-10x %#-10x %s%s"
                  % (s["i"], hex(s["x22"]), hex(s["glob"]), s["u0"], s["u4"],
                     s["u1c68"], s["u1c6c"], cls,
                     "（槽%d）" % slot if slot is not None else ""))
        print("  E) Begin memset 前记录样本（0x940 区）：")
        print("     %-3s %-18s %-12s %-12s %s"
              % ("组", "x23(record)", "u32[+1C6C]", "u32[+C98]", "池归属"))
        for s in d["e"]["samples"]:
            if not s["used"]:
                continue
            cls, slot = pool_class(s["x23"])
            print("     %-3d %-18s %#-10x %#-10x %s%s"
                  % (s["i"], hex(s["x23"]), s["gate"], s["c98"], cls,
                     "（槽%d）" % slot if slot is not None else ""))
        if d["d"]["count"]:
            print("\n  统计：D 命中 %d 次；x22 去重 %d 个；u1c6c 非 0 %d/%d；"
                  "E 命中 %d 次；E 门值非 0 %d/%d"
                  % (d["d"]["count"],
                     len({s["x22"] for s in d["d"]["samples"] if s["used"]}),
                     sum(1 for s in d["d"]["samples"] if s["used"] and s["u1c6c"]),
                     len(d["d"]["used"]),
                     d["e"]["count"],
                     sum(1 for s in d["e"]["samples"] if s["used"] and s["gate"]),
                     len(d["e"]["used"])))

        # ---------------- 自动判读 ----------------
        j = judge(d)
        print("\n=== ★ 自动判读 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  fill=%s  pool=%s  wipe=%s" % (j["fill"], j["pool"], j["wipe"]))
        print("  => 【%s】" % j["verdict"])
        if j["next_step"]:
            print("     下一步：", j["next_step"])
        print("  判读码：FILL_NOT_RUN / POOL_MATCH / POOL_DIFFER / WIPE_BY_MEMSET / NOT_WIPE /")
        print("          FILL_WRITTEN_THEN_WIPED / FILL_WRITTEN_NOT_WIPED / FILL_DEST_DIFFER_POOL")
        snap["fields"] = d
        snap["derived"] = dict(gate=gate, judge=j)
    finally:
        try:
            c.close()
        except Exception:
            pass

    if args.label:
        out = HERE / ("read_v57_%s.json" % args.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False))
        print("\n快照已存: %s" % out)
    print("\n判读完成。")
    return 0 if snap["derived"]["gate"]["all"] else 2


if __name__ == "__main__":
    sys.exit(main())

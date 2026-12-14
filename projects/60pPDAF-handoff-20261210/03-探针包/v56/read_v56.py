#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v56.py -- v5.6「PAS 描述符填充链探针」判读：live 门禁 + 洞解码 + 自动判读

用法（仓库根执行；服务模式 2370，60p 录制结束→电源周期后）：
  .venv-mac/bin/python work/s9port/probe/v56/read_v56.py
  .venv-mac/bin/python work/s9port/probe/v56/read_v56.py --label 60p --raw
  .venv-mac/bin/python work/s9port/probe/v56/read_v56.py --self-test   # 离线自测

live 门禁（全部只读）：
  cave_fill/gateA/gateB  file 0x1B80/0x1C40/0x1CE0 PA 0x4_1CA37B80/…/
                         == cave_*.bin（== 才说明已装；cave 区 staging 时允许任意）
  hook_fill/gateA/gateB  file 0x8CB1B0/0x89D408/0x89D458 ∈ {stock, 本包 b}（==本包才算装）
  h1v3 / E1 / E2         前序包只读核对（与 v5.5 完全相同；m7_payload.bin 存在才核对）

洞解码（PA 0x4_1A000000，读 0x500..0x840）：
  A 填充 thunk 入口：0x500 magic 0xBABA / 0x504 count / 0x540+idx*8 LR / 0x580+idx*8 x0 /
     0x5C0+idx*8 x1 / 0x600+idx*4 u32[x0] / 0x620+idx*4 u32[x0+4]=msg+4 /
     0x640+idx*4 u32[x1+4]
  B 门 A 现场：0x660 magic 0xBBBB / 0x664 count / 0x668 idx / 0x680+idx*8 x20 /
     0x6C0+idx*8 [x20+0x198] / 0x700+idx*4 门A 值
  C 门 B 现场：0x740 magic 0xBCBC / 0x744 count / 0x748 idx / 0x750+idx*4 w1 /
     0x780+idx*8 x20 / 0x7C0+idx*8 x22

自动判读（主判 + 门诊断）：
  FILL_RUN              : hook A count>0 且 msg+4 非 0 ⇒ 填充 thunk 执行且写者门通过
  FILL_RUN_MSG4_0       : hook A count>0 但 8 组样本 u32[msg+4] 全 0
                          ⇒ 写者 0xD4BBE4 `cbz w5` 提前返回（描述符仍未填）★关键分支
  FILL_NOT_RUN          : hook A count=0 ⇒ 未进填充 thunk（结合门诊断看卡在哪）
  DOOR_B_BLOCK          : fill 未跑 且 门B count>0 且 w1 全 0 ⇒ 旗标数组扫描为空，卡在门 B
  DOOR_A_BLOCK          : fill 未跑 且 门A count>0 且门A 值出现 1/2 之外 ⇒ 走 0x89D420 旁路
  （DOOR_A_PASS/DOOR_B_PASS 为通过侧诊断；count=0 的门记 UNKNOWN）
  LR 0x89E930 = 视频 capture monitor 调用点；0x8B4984 = 静照侧调用点。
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
META = json.loads((HERE / "build_v56.json").read_text())
CAVE = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("fill", "gateA", "gateB")}

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
CAVE_PA = {k: int(META["caves"][k]["pa"]) for k in CAVE}
HOOK_PA = {k: int(META["hooks"][k]["site_pa"]) for k in ("fill", "gateA", "gateB")}
HOLE_PA = 0x4_1A000000
HOOK_STOCK = {k: bytes.fromhex(META["hooks"][k]["orig_le"]) for k in HOOK_PA}
HOOK_NEW = {k: bytes.fromhex(META["hooks"][k]["new_le"]) for k in HOOK_PA}

# ---- 前序包只读门禁（与 v5.5 相同，不写）----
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

# 洞字段偏移（与 build_v56.py 一致）
D = dict(fill_magic=0x500, fill_count=0x504,
         fill_lr=0x540, fill_x0=0x580, fill_x1=0x5C0,
         fill_m0=0x600, fill_m4=0x620, fill_f4=0x640,
         a_magic=0x660, a_count=0x664, a_idx=0x668,
         a_x20=0x680, a_mid=0x6C0, a_gate=0x700,
         b_magic=0x740, b_count=0x744, b_idx=0x748,
         b_w1=0x750, b_x20=0x780, b_x22=0x7C0,
         begin=0x500, end=0x840)
MAGIC = dict(fill=0xBABA, doorA=0xBBBB, doorB=0xBCBC)
LR_MAP = {0x89E930: "video capture_monitor（BL @0x89E92C）",
          0x8B4984: "photo capture（BL @0x8B4980）"}


# ================================================================ 解码 / 判读
def _used(count):
    if not count:
        return []
    return sorted({h & 7 for h in range(max(1, count - 7), count + 1)})


def decode(raw):
    """raw: 洞 0x500..0x840（0x340B）。返回 dict。"""
    def g4(off):
        return struct.unpack_from("<I", raw, off - D["begin"])[0]

    def g8(off):
        return struct.unpack_from("<Q", raw, off - D["begin"])[0]

    def u4(base, i):
        return g4(base + i * 4)

    def u8(base, i):
        return g8(base + i * 8)

    d = dict(fill=dict(magic=g4(D["fill_magic"]), count=g4(D["fill_count"])),
             doorA=dict(magic=g4(D["a_magic"]), count=g4(D["a_count"]),
                        idx=g4(D["a_idx"])),
             doorB=dict(magic=g4(D["b_magic"]), count=g4(D["b_count"]),
                        idx=g4(D["b_idx"])))
    for name, cnt in (("fill", d["fill"]["count"]), ("doorA", d["doorA"]["count"]),
                      ("doorB", d["doorB"]["count"])):
        d[name]["used"] = _used(cnt)
    d["fill"]["samples"] = [dict(i=i, used=i in d["fill"]["used"], lr=u8(D["fill_lr"], i),
                                 x0=u8(D["fill_x0"], i), x1=u8(D["fill_x1"], i),
                                 msg0=u4(D["fill_m0"], i), msg4=u4(D["fill_m4"], i),
                                 f4=u4(D["fill_f4"], i)) for i in range(8)]
    d["doorA"]["samples"] = [dict(i=i, used=i in d["doorA"]["used"],
                                  x20=u8(D["a_x20"], i), mid=u8(D["a_mid"], i),
                                  gate=u4(D["a_gate"], i)) for i in range(8)]
    d["doorB"]["samples"] = [dict(i=i, used=i in d["doorB"]["used"],
                                  w1=u4(D["b_w1"], i), x20=u8(D["b_x20"], i),
                                  x22=u8(D["b_x22"], i)) for i in range(8)]
    return d


def _lr_name(lr):
    f = lr - APP_VA
    return LR_MAP.get(f, "未知调用点 file %#x" % f)


def judge(d):
    out = dict(verdict=None, fill="FILL_NOT_RUN", fill_run=False, msg4_all_zero=None,
               door_a="DOOR_A_UNKNOWN", door_b="DOOR_B_UNKNOWN",
               reasons=[], next_step="", lrs=[], gate_values=[], w1_values=[])
    fr = d["fill"]
    da, db = d["doorA"], d["doorB"]
    out["fill_run"] = fr["magic"] == MAGIC["fill"] and fr["count"] > 0
    out["fill"] = "FILL_RUN" if out["fill_run"] else "FILL_NOT_RUN"
    fs = [s for s in fr["samples"] if s["used"]]
    ds = [s for s in da["samples"] if s["used"]]
    es = [s for s in db["samples"] if s["used"]]
    out["lrs"] = sorted({s["lr"] for s in fs})
    out["gate_values"] = [s["gate"] for s in ds]
    out["w1_values"] = [s["w1"] for s in es]

    # ---- 门 A 诊断（门值 ∈ {1,2} 为通过；否则走 0x89D420 旁路） ----
    if not da["magic"] == MAGIC["doorA"] or da["count"] == 0:
        out["door_a"] = "DOOR_A_UNKNOWN"
        out["reasons"].append("门 A: magic=%#x count=%d ⇒ 站点未命中（0x89D400 cbz 旁路 / 未到该分支）"
                              % (da["magic"], da["count"]))
    elif all(s["gate"] in (1, 2) for s in ds):
        out["door_a"] = "DOOR_A_PASS"
        out["reasons"].append("门 A: 通过（gate 值 %s ∈ {1,2}；1→0x89D430 预处理，2→0x89D43C 扫描）"
                              % out["gate_values"])
    else:
        out["door_a"] = "DOOR_A_BLOCK"
        out["reasons"].append("门 A: 出现 1/2 之外的值 %s ⇒ 走 0x89D420 旁路（bl 0x89AD70）"
                              % out["gate_values"])

    # ---- 门 B 诊断（w1!=0 才会 cbnz 进填充块 0x89E8BC） ----
    if not db["magic"] == MAGIC["doorB"] or db["count"] == 0:
        out["door_b"] = "DOOR_B_UNKNOWN"
        out["reasons"].append("门 B: magic=%#x count=%d ⇒ 站点未命中（0x89D3FC/0x89D400 旁路 / 未到扫描段）"
                              % (db["magic"], db["count"]))
    elif any(s["w1"] != 0 for s in es):
        out["door_b"] = "DOOR_B_PASS"
        out["reasons"].append("门 B: 通过（扫描 w1 值 %s，至少一次非 0 ⇒ cbnz 取 ⇒ 进填充块）"
                              % out["w1_values"])
    else:
        out["door_b"] = "DOOR_B_BLOCK"
        out["reasons"].append("门 B: 阻塞（%d 次采样 w1 全 0 ⇒ cbnz 不取 ⇒ 跳过 0x89E8BC 填充块）"
                              % db["count"])

    # ---- 主判 ----
    if out["fill_run"]:
        out["msg4_all_zero"] = all(s["msg4"] == 0 for s in fs)
        if out["msg4_all_zero"]:
            out["verdict"] = "FILL_RUN_MSG4_0"
            out["reasons"].append(
                "★ 填充 thunk 执行了（count=%d），但 8 组样本 u32[msg+4] 全 0 ⇒ "
                "写者 0xD4BBE4 `ldr w5,[x19,#4]; cbz w5,0xD4BD80` 提前返回，未 memcpy 到 record+0x1C68"
                % fr["count"])
            out["next_step"] = ("msg+4 = req[4]（type/idx/状态字）由 builder 0x8CBDA0 从 req 头拷贝；"
                                "下一步查 60p 请求头 req[4] 为何为 0（builder 入参 / capture 请求类型），"
                                "或按 deep_s9_descriptor §7 用 S5 自己的 builder+thunk 就地重填")
        else:
            out["verdict"] = "FILL_RUN"
            out["reasons"].append(
                "fill thunk 执行且 msg+4 非 0（样本 %s）⇒ 写者门通过、memcpy 应已执行；"
                "若 End 仍 NULL 则查 type/idx 与记录池归属"
                % [hex(s["msg4"]) for s in fs])
            out["next_step"] = "对照 v5.5 End 探针：确认 record+0x1C6C 是否已非 0（填充链正常）"
    else:
        if out["door_b"] == "DOOR_B_BLOCK":
            out["verdict"] = "DOOR_B_BLOCK"
            out["next_step"] = ("门 B 旗标数组全 0 ⇒ 查 0x89D43C 扫描数组来源（x22/[sp+0xB8] 设置于 "
                                "0x89D3CC 附近，与 x19+0x31/0x32/0x34/0x36/0x37/0x3a/0x3b 联动）；"
                                "60p 下该数组可能无待下发 set-block 条目")
        elif out["door_a"] == "DOOR_A_BLOCK":
            out["verdict"] = "DOOR_A_BLOCK"
            out["next_step"] = ("门 A 值落在 1/2 之外 ⇒ 查 [[x20+0x198]+0x18000+0x854] 模式/状态源；"
                                "该分支走 0x89D420（bl 0x89AD70），预处理不同")
        else:
            out["verdict"] = "FILL_NOT_RUN"
            out["next_step"] = ("两门未见阻塞但填充 thunk 未执行 ⇒ 查 builder 0x89E8E0 前分支条件"
                                "（0x89E8B4 之前）/ capture monitor 是否在该模式走到 0x89E92C；"
                                "或 hook A 未装（先看 live 门禁 hook_fill）")
    return out


def judge_name(j):
    return j["verdict"]


# ================================================================ 离线自测
def _mk(fill=(0, []), doorA=(0, []), doorB=(0, [])):
    """合成洞 raw 0x500..0x840。fill=(count,[(lr,x0,x1,msg0,msg4,f4)]) 等。"""
    raw = bytearray(D["end"] - D["begin"])

    def w4(off, v):
        struct.pack_into("<I", raw, off - D["begin"], v & 0xFFFFFFFF)

    def w8(off, v):
        struct.pack_into("<Q", raw, off - D["begin"], v & 0xFFFFFFFFFFFFFFFF)

    if fill[0]:
        w4(D["fill_magic"], MAGIC["fill"]); w4(D["fill_count"], fill[0])
        for h, vals in enumerate(fill[1], 1):
            i = h & 7
            w8(D["fill_lr"] + i * 8, vals[0]); w8(D["fill_x0"] + i * 8, vals[1])
            w8(D["fill_x1"] + i * 8, vals[2]); w4(D["fill_m0"] + i * 4, vals[3])
            w4(D["fill_m4"] + i * 4, vals[4]); w4(D["fill_f4"] + i * 4, vals[5])
    if doorA[0]:
        w4(D["a_magic"], MAGIC["doorA"]); w4(D["a_count"], doorA[0])
        for h, vals in enumerate(doorA[1], 1):
            i = h & 7
            w4(D["a_idx"], i); w8(D["a_x20"] + i * 8, vals[0])
            w8(D["a_mid"] + i * 8, vals[1]); w4(D["a_gate"] + i * 4, vals[2])
    if doorB[0]:
        w4(D["b_magic"], MAGIC["doorB"]); w4(D["b_count"], doorB[0])
        for h, vals in enumerate(doorB[1], 1):
            i = h & 7
            w4(D["b_idx"], i); w4(D["b_w1"] + i * 4, vals[0])
            w8(D["b_x20"] + i * 8, vals[1]); w8(D["b_x22"] + i * 8, vals[2])
    return bytes(raw)


REC = 0x1_16E64000
MID = 0x1_16E65000


def self_test():
    print("=== read_v56 离线自测（合成洞数据，不连相机）===")
    LR = APP_VA + 0x89E930
    cases = [
        # 1) 全零 ⇒ 未装/未录制
        ("FILL_NOT_RUN", _mk()),
        # 2) fill 未跑 + 门B 命中 w1 全 0 ⇒ DOOR_B_BLOCK
        ("DOOR_B_BLOCK", _mk(doorB=(4, [(0, REC, 0x1_16E66000)] * 4))),
        # 3) fill 未跑 + 门A gate=3 ⇒ DOOR_A_BLOCK
        ("DOOR_A_BLOCK", _mk(doorA=(2, [(REC, MID, 3), (REC, MID, 3)]),
                             doorB=(2, [(2, REC, 0x1_16E66000)] * 2))),
        # 4) fill 跑了但 msg+4 全 0 ⇒ FILL_RUN_MSG4_0
        ("FILL_RUN_MSG4_0", _mk(fill=(1, [(LR, 0x1_16E63000, REC, 0x11223344, 0, 0)]))),
        # 5) fill 跑了 msg+4 非 0 ⇒ FILL_RUN
        ("FILL_RUN", _mk(fill=(2, [(LR, 0x1_16E63000, REC, 0x11223344, 0x00330000, 0)] * 2))),
        # 6) 两门都过但 fill count=0 ⇒ FILL_NOT_RUN（其他分支）
        ("FILL_NOT_RUN", _mk(doorA=(1, [(REC, MID, 1)]),
                             doorB=(1, [(2, REC, 0x1_16E66000)]))),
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
    # 门诊断细断言
    j = judge(decode(cases[1][1]))
    ok = j["door_b"] == "DOOR_B_BLOCK" and j["fill"] == "FILL_NOT_RUN"
    print("  [%s] 门B诊断=DOOR_B_BLOCK + fill=FILL_NOT_RUN" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    j = judge(decode(cases[2][1]))
    ok = j["door_a"] == "DOOR_A_BLOCK" and j["door_b"] == "DOOR_B_PASS"
    print("  [%s] 门A诊断=DOOR_A_BLOCK + 门B=DOOR_B_PASS" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    j = judge(decode(cases[3][1]))
    ok = j["msg4_all_zero"] is True and j["lrs"] == [LR] and j["fill_run"]
    print("  [%s] FILL_RUN_MSG4_0：msg4_all_zero + LR 调用点解析" % ("PASS" if ok else "FAIL"))
    fail += 0 if ok else 1
    # 槽轮转：count=9 ⇒ 8 组 used
    d = decode(_mk(fill=(9, [(LR, 0x1_16E63000, REC, 0, 0, 0)] * 9)))
    ok = d["fill"]["used"] == list(range(8))
    d1 = decode(_mk(fill=(1, [(LR, 0x1_16E63000, REC, 0, 0, 0)])))
    ok = ok and d1["fill"]["used"] == [1]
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
        print("=== live 门禁（v5.6：3 cave / 3 hook / h1v3 / E1 / E2，全部只读）===")
        gate = {}
        for k in ("fill", "gateA", "gateB"):
            live = rd(c, CAVE_PA[k], len(CAVE[k]), "cave_%s" % k)
            gate["cave_%s" % k] = live == CAVE[k]
            print("  cave_%-5s %#011x len %3d: %s"
                  % (k, CAVE_PA[k], len(CAVE[k]),
                     "OK(cave_%s.bin)" % k if gate["cave_%s" % k] else "!! 非本包"))
        for k in ("fill", "gateA", "gateB"):
            live = rd(c, HOOK_PA[k], 4, "hook_%s" % k)
            gate["hook_%s" % k] = live == HOOK_NEW[k]
            gate["hook_%s_stock" % k] = live == HOOK_STOCK[k]
            print("  hook_%-5s file %#08x: %s %s"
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
        gate["installed"] = all(gate["hook_%s" % k] for k in ("fill", "gateA", "gateB"))
        gate["caves_ok"] = all(gate["cave_%s" % k] for k in ("fill", "gateA", "gateB"))
        gate["all"] = gate["installed"]  # 主门禁 = hook 已装；cave/h1v3/E1/E2 作判读折扣
        print("  门禁 => %s（installed=%s caves=%s h1v3=%s E1=%s E2=%s）"
              % ("ALL PASS" if gate["all"] else "FAIL（hook 未装/未知）",
                 gate["installed"], gate["caves_ok"], gate["h1v3"], gate["e1"], gate["e2"]))

        # ---------------- 洞解码 ----------------
        raw = rd(c, HOLE_PA + D["begin"], D["end"] - D["begin"], "hole")
        if args.raw:
            print("\nraw hole %#x..%#x: %s" % (D["begin"], D["end"], raw.hex()))
        d = decode(raw)
        print("\n=== 洞样本（PA %#x，读 %#x..%#x）===" % (HOLE_PA, D["begin"], D["end"]))
        for name, tag, magic in (("fill", "A 填充 thunk 入口 file 0x8CB1B0", MAGIC["fill"]),
                                 ("doorA", "B 门 A 现场 file 0x89D408", MAGIC["doorA"]),
                                 ("doorB", "C 门 B 现场 file 0x89D458", MAGIC["doorB"])):
            h = d[name]
            print("  [%s] magic=%#x（%s） count=%d 覆盖槽=%s"
                  % (tag, h["magic"], "OK" if h["magic"] == magic else "未执行",
                     h["count"], h["used"]))
        print("\n  A) 填充 thunk 入口样本（0x500 区）：")
        print("     %-3s %-18s %-18s %-18s %-10s %-12s %s"
              % ("组", "LR(x30)", "x0(msg)", "x1", "u32[x0]", "u32[x0+4]", "u32[x1+4]"))
        for s in d["fill"]["samples"]:
            if not s["used"]:
                continue
            print("     %-3d %-18s %-18s %-18s %-10s %-12s %s    LR=%s"
                  % (s["i"], hex(s["lr"]), hex(s["x0"]), hex(s["x1"]), hex(s["msg0"]),
                     hex(s["msg4"]), hex(s["f4"]),
                     _lr_name(s["lr"]) if s["lr"] else "-"))
        print("  B) 门 A 样本（0x660 区）：")
        print("     %-3s %-18s %-18s %s" % ("组", "x20", "[x20+0x198]", "门A 值"))
        for s in d["doorA"]["samples"]:
            if not s["used"]:
                continue
            print("     %-3d %-18s %-18s %d%s"
                  % (s["i"], hex(s["x20"]), hex(s["mid"]), s["gate"],
                     "  OK(1/2)" if s["gate"] in (1, 2) else "  !! 非 1/2"))
        print("  C) 门 B 样本（0x740 区）：")
        print("     %-3s %-10s %-18s %s" % ("组", "w1", "x20", "x22(扫描游标)"))
        for s in d["doorB"]["samples"]:
            if not s["used"]:
                continue
            print("     %-3d %-10d %-18s %s"
                  % (s["i"], s["w1"], hex(s["x20"]), hex(s["x22"])))

        # ---------------- 自动判读 ----------------
        j = judge(d)
        print("\n=== ★ 自动判读 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  fill=%s  doorA=%s  doorB=%s" % (j["fill"], j["door_a"], j["door_b"]))
        print("  => 【%s】" % j["verdict"])
        if j["next_step"]:
            print("     下一步：", j["next_step"])
        print("  判读码：FILL_RUN / FILL_RUN_MSG4_0 / FILL_NOT_RUN / DOOR_A_BLOCK / DOOR_B_BLOCK")
        snap["fields"] = d
        snap["derived"] = dict(gate=gate, judge=j)
    finally:
        try:
            c.close()
        except Exception:
            pass

    if args.label:
        out = HERE / ("read_v56_%s.json" % args.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False))
        print("\n快照已存: %s" % out)
    print("\n判读完成。")
    return 0 if snap["derived"]["gate"]["all"] else 2


if __name__ == "__main__":
    sys.exit(main())

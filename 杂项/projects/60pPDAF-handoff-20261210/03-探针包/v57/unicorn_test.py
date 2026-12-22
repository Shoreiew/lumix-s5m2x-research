#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v5.7「填充目标/时序探针」离线验证（Unicorn 2.1.x，不连相机）

覆盖（>=25 断言，实际 ~110）：
  A) 包级：cave_d 148B / cave_e 120B、4 desc / NEW=276B<=0x400、FLAGS=1、窗口、
     cave 落 stock 零区 0x1F80..0x20C0 且不与 v5.4/v5.5/v5.6 cave、veneer 表重叠；
     两个 hook 原字（镜像断言值）与新 b 目标 = cave；cave 尾部重放字/尾 b 目标；
     capstone 审计（指令数 / adrp 页 / 守卫序列 / 洞写白名单 / deref 顺序）。
  B) cave_d（hook D，memcpy 之后）：magic/count/idx 落洞；x22 / 池全局指针 /
     u32[x22] / u32[x22+4] / u32[x22+0x1C68] / u32[x22+0x1C6C] 全部采样正确；
     x1 重放为 0x2200；PC=原 next；x0/x2-x9/x18-x30/SP 保持、x22 只读；
     只写洞 0x800..0x9FF；8 次槽轮转。
  C) cave_d 守卫：x22=0/0xDEADBEEF/低于下界/命中上界 ⇒ 不 deref/不 fault，
     x22+全局指针槽仍写、u32 槽=0；窗口边界 0x1_0F000000 / 0x1_3FFFFxxx 接受；
     x22 窗口内但页未映射 ⇒ fault 在首个 deref，magic/count/x22/全局指针在 fault 前已落盘。
  D) cave_e（hook E，Begin memset 之前）：magic/count；x23 / u32[x23+0x1C6C] /
     u32[x23+0xC98] 采样；x0 重放为 x23；PC=原 next；寄存器保持 / x23 只读；
     只写洞 0x940..0x9FF，不碰 cave_d 区 0x800..0x93F；8 次槽轮转。
  E) cave_e 守卫：x23 非法 ⇒ 不 deref/不 fault；窗口边界接受；未映射 ⇒ fault 且
     magic/count/x23 已落盘。
  F) 两 cave 互不污染：同内存连跑 D/E，magic/count 独立；洞 0x000..0x7FF 与
     0xA00..0x1000 全程不写。

用法：.venv-mac/bin/python work/s9port/probe/v57/unicorn_test.py
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
META = json.loads((HERE / "build_v57.json").read_text())
CAVE = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("d", "e")}


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE = 0x1_1A000000
POOL_GLOBAL_VA = 0x1_1D7820F8

CV = {k: hx(v["va"]) for k, v in META["caves"].items()}
CV_LEN = {k: v["len"] for k, v in META["caves"].items()}
HVA = {k: hx(v["site_va"]) for k, v in META["hooks"].items()}
HPA = {k: hx(v["site_pa"]) for k, v in META["hooks"].items()}
NEWW = {k: bytes.fromhex(v["new_le"]) for k, v in META["hooks"].items()}
ORIGW = {k: bytes.fromhex(v["orig_le"]) for k, v in META["hooks"].items()}
NEXT = {k: hx(v["next_va"]) for k, v in META["hooks"].items()}

# 洞字段偏移（与 build_v57.py IDX 一致；test_package 会核对字段表名字）
D = dict(d_magic=0x800, d_count=0x804,
         d_x22=0x840, d_glob=0x880,
         d_u0=0x8C0, d_u4=0x8E0, d_u1c68=0x900, d_u1c6c=0x920,
         e_magic=0x940, e_count=0x944,
         e_x23=0x980, e_gate=0x9C0, e_c98=0x9E0)
HOLE_BEGIN, HOLE_END = 0x800, 0xA00

MAGIC = dict(d=0xBDBD, e=0xBEBE)

# 假内存
REC = 0x1_17B74398                    # cmd2 池首槽（0x1_17B74398 + 0*0x22B8）
REC2 = REC + 2 * 0x22B8               # cmd2 池第 3 槽（Begin 侧样本用）
GLOBAL = 0x1_17B74000                 # u64[0x1_1D7820F8] 池全局指针
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
GUARD_LO = 0x1_0F000000
GUARD_HI = 0x1_40000000

V_U0 = 0xA1B2C3D4
V_U4 = 0x11223344
V_1C68 = 0x55667788
V_1C6C = 0x20450291
V_E_GATE = 0x99AABBCC
V_E_C98 = 0x12345678

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def w32(m, a, v):
    m.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))


def w64(m, a, v):
    m.mem_write(a, struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))


def dec_b(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def read_x(m, r):
    return m.reg_read(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % r))


def w_x(m, r, v):
    m.reg_write(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % r),
                v & 0xFFFFFFFFFFFFFFFF)


SENT = {r: 0x1000 + r for r in range(31)}

# 需要映射的页（cave_d 从 0x1_1CA37F80 起跨 0x1CA38000 页界）
BASE_PAGES = [
    (HOLE, 0x1000),
    (CV["d"] & ~0xFFF, 0x1000), ((CV["d"] & ~0xFFF) + 0x1000, 0x1000),  # cave_d 跨页
    (CV["e"] & ~0xFFF, 0x1000),
    (HVA["d"] & ~0xFFF, 0x1000),        # hook D 站点页
    (POOL_GLOBAL_VA & ~0xFFF, 0x1000),  # 池全局指针数据页
    (HVA["e"] & ~0xFFF, 0x1000),
    (0x1_17B70000, 0x10000),            # 记录池区（含 +0x1C6C/+0xC98 跨页）
    (GUARD_LO, 0x2000),                 # 窗口下界边界测试
    (0x1_3FFF_F000, 0x1000), (0x1_4000_0000, 0x1000),  # 窗口上界边界测试
    (STACK, 0x10000),
]


def make_uc(pages):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in sorted(set(pages)):
        base &= ~0xFFF
        m.mem_map(base, (size + 0xFFF) & ~0xFFF)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_mem(m):
    m.mem_write(HOLE, b"\0" * 0x1000)
    for k in ("d", "e"):
        m.mem_write(CV[k], CAVE[k])
        m.mem_write(HVA[k], NEWW[k])
    # 池全局指针
    w64(m, POOL_GLOBAL_VA, GLOBAL)
    # 记录池首槽（cave_d）
    w32(m, REC, V_U0)
    w32(m, REC + 4, V_U4)
    w32(m, REC + 0x1C68, V_1C68)
    w32(m, REC + 0x1C6C, V_1C6C)
    # Begin 侧样本槽（cave_e）
    w32(m, REC2 + 0x1C6C, V_E_GATE)
    w32(m, REC2 + 0xC98, V_E_C98)
    # 窗口边界页里的可读数据
    w32(m, GUARD_LO, 0x0F0F0F0F)
    w32(m, GUARD_LO + 0x1C68, 0x11112222)
    w32(m, GUARD_LO + 0x1C6C, 0x33334444)
    w32(m, 0x1_3FFF_FFFF, 0xAAAA5555)


def init_regs(m, kind):
    for r in range(31):
        w_x(m, r, SENT[r])
    m.reg_write(UC_ARM64_REG_SP, SP0)
    w_x(m, 18, SENT[18])
    if kind == "d":
        w_x(m, 22, REC)                 # 本次 memcpy 的目标记录
        w_x(m, 1, 0x120)                # 站点前 x1（memcpy 长度；会被重放覆盖）
    else:
        w_x(m, 23, REC2)                # Begin 的 record
        w_x(m, 0, 0x1_16EA62D8)         # 站点前 x0（会被重放覆盖）


def fresh(kind):
    m = make_uc(BASE_PAGES)
    init_mem(m)
    init_regs(m, kind)
    return m


def run(m, kind, until=None):
    until = NEXT[kind] if until is None else until
    m.emu_start(HVA[kind], until)
    return m.reg_read(UC_ARM64_REG_PC)


def hole32(m, off):
    return u32(m, HOLE + off)


def hole64(m, off):
    return u64(m, HOLE + off)


def check_keep(m, kind):
    """cave 只用 x10-x17 scratch；重放语义只允许改 D:x1 / E:x0。"""
    allow = {"x1"} if kind == "d" else {"x0"}
    scratch = {"x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17"}
    role = "x22" if kind == "d" else "x23"
    bad = []
    for r in range(31):
        nm = "x%d" % r
        if nm in allow or nm in scratch:
            continue
        got = read_x(m, r)
        want = SENT[r]
        if nm == role:
            want = REC if kind == "d" else REC2
        if got != want:
            bad.append((nm, hex(want), hex(got)))
    return bad


def only_hole_range(m, lo, hi):
    """洞 [lo,hi) 之外全零。"""
    parts = []
    if lo > 0:
        parts.append(m.mem_read(HOLE, lo) == b"\0" * lo)
    if hi < 0x1000:
        parts.append(m.mem_read(HOLE + hi, 0x1000 - hi) == b"\0" * (0x1000 - hi))
    return all(parts)


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 / 静态审计 ===")
    total = sum(CV_LEN.values())
    ck("A: cave 长度 d=148B / e=120B", CV_LEN["d"] == 148 and CV_LEN["e"] == 120,
       "%d/%d" % (CV_LEN["d"], CV_LEN["e"]))
    ck("A: 4 desc（caveD,hookD,caveE,hookE）", META["stage"]["ndesc"] == 4 ==
       len(META["stage"]["descs"]), str(META["stage"]["ndesc"]))
    ck("A: NEW=276B <= 0x400", META["stage"]["new_total"] == 276 <= 0x400,
       "%dB" % META["stage"]["new_total"])
    ck("A: NEW == 两 cave + 2×4B", META["stage"]["new_total"] == total + 8)
    ck("A: cave 长度 json == bin", all(CV_LEN[k] == len(CAVE[k]) for k in CAVE))
    ck("A: cave_d 落 stock 零区 file 0x1F80..0x2014",
       META["caves"]["d"]["file"] == 0x1F80 and 0x1F80 + CV_LEN["d"] == 0x2014,
       META["caves"]["d"]["stock_zero_span"].__str__())
    ck("A: cave_e 落 stock 零区 file 0x2040..0x20B8",
       META["caves"]["e"]["file"] == 0x2040 and 0x2040 + CV_LEN["e"] == 0x20B8)
    ck("A: 两 cave 都在 stock 零区 0x1B78..0x3000",
       all(0x1B78 <= META["caves"][k]["file"] and
           META["caves"][k]["file"] + CV_LEN[k] <= 0x3000 for k in CAVE))
    ck("A: cave 避开 v5.4(0x1DC0..0x1E84)/v5.5(0x1E90..0x1F6C)/v5.6(0x1B80/0x1C40/0x1CE0)",
       all(META["caves"][k]["file"] >= 0x1F6C for k in CAVE))
    ck("A: 两 cave 不重叠", 0x1F80 + CV_LEN["d"] <= 0x2040)
    ck("A: veneer 表 0x19BC..0x1B78 未被覆盖", all(META["caves"][k]["file"] >= 0x1B78
                                                   for k in CAVE))
    desc = bytes.fromhex(META["stage"]["desc_bytes_hex"])
    parsed = [struct.unpack_from("<QII", desc, i * 16) for i in range(4)]
    exp = [(hx(META["caves"]["d"]["pa"]), CV_LEN["d"], 0),
           (HPA["d"], 4, CV_LEN["d"]),
           (hx(META["caves"]["e"]["pa"]), CV_LEN["e"], CV_LEN["d"] + 4),
           (HPA["e"], 4, CV_LEN["d"] + 4 + CV_LEN["e"])]
    ck("A: 4 desc 解析（PA/len/src_off：caveD,hookD,caveE,hookE）", parsed == exp, str(parsed))
    ck("A: MB_FLAGS=1", META["stage"]["flags"] == 1)
    ck("A: 窗0 = 0x4_10000000..0x4_30000000",
       META["stage"]["win0"] == ["0x410000000", "0x430000000"])
    ck("A: 窗1 = 洞 0x4_1A000000..+0x1000",
       META["stage"]["win1"] == ["0x41a000000", "0x41a001000"])
    ck("A: 所有 desc PA ∈ 窗0", all(0x4_10000000 <= p[0] < 0x4_30000000 for p in parsed))
    # hook 原字（镜像断言值，◆）
    ck("A: hook D 原字 014084d2 = mov x1,#0x2200（file 0xD4BCD0）",
       ORIGW["d"] == bytes.fromhex("014084d2") and
       struct.unpack("<I", ORIGW["d"])[0] == 0xD2844001)
    ck("A: hook E 原字 e00317aa = mov x0,x23（file 0xD3B514）",
       ORIGW["e"] == bytes.fromhex("e00317aa") and
       struct.unpack("<I", ORIGW["e"])[0] == 0xAA1703E0)
    ck("A: hook D/E 站点 file 0xD4BCD0 / 0xD3B514",
       META["hooks"]["d"]["file"] == 0xD4BCD0 and META["hooks"]["e"]["file"] == 0xD3B514)
    # 新 b 目标 = cave
    for k in ("d", "e"):
        nw = struct.unpack("<I", NEWW[k])[0]
        ck("A: hook %s 新 b 目标 = cave VA" % k,
           (nw & 0xFC000000) == 0x14000000 and dec_b(HVA[k], nw) == CV[k],
           "%#x -> %#x" % (HVA[k], CV[k]))
    # 尾部重放 + 尾 b
    ck("A: cave_d 倒数第 2 字 = 重放 mov x1,#0x2200",
       struct.unpack_from("<I", CAVE["d"], CV_LEN["d"] - 8)[0] == 0xD2844001)
    ck("A: cave_d 尾 b = 原 next file 0xD4BCD4",
       dec_b(CV["d"] + CV_LEN["d"] - 4,
             struct.unpack_from("<I", CAVE["d"], CV_LEN["d"] - 4)[0]) == NEXT["d"])
    ck("A: cave_e 倒数第 2 字 = 重放 mov x0,x23",
       struct.unpack_from("<I", CAVE["e"], CV_LEN["e"] - 8)[0] == 0xAA1703E0)
    ck("A: cave_e 尾 b = 原 next file 0xD3B518",
       dec_b(CV["e"] + CV_LEN["e"] - 4,
             struct.unpack_from("<I", CAVE["e"], CV_LEN["e"] - 4)[0]) == NEXT["e"])
    # 字段表
    names = [f["name"] for f in META["hole"]["fields"]]
    for want in ("D_magic", "D_count", "D_x22[0]", "D_pool_global[7]", "D_u32_1C6C[0]",
                 "E_magic", "E_count", "E_gate_1C6C[0]", "E_u32_C98[7]"):
        ck("A: 洞字段表含 %s" % want, want in names)
    ck("A: 洞字段表 76 项（D 50 + E 26）", len(META["hole"]["fields"]) == 76,
       str(len(META["hole"]["fields"])))
    # capstone 审计（复用 build 函数）
    import build_v57 as BV
    aud = {k: BV.audit_cave(k, CAVE[k], CV[k]) for k in CAVE}
    ck("A: capstone 审计 insn = 37 / 30",
       (aud["d"]["insn"], aud["e"]["insn"]) == (37, 30),
       "%d/%d" % (aud["d"]["insn"], aud["e"]["insn"]))
    ck("A: cave_d adrp = 洞页 + 池全局页；cave_e = 洞页",
       aud["d"]["adrp_pages"] == [hex(HOLE), "0x11d782000"] and
       aud["e"]["adrp_pages"] == [hex(HOLE)])
    ck("A: 两 cave 各 2×dc civac + 2×dsb（早 flush + 尾 flush）",
       aud["d"]["dc_civac"] == 2 and aud["d"]["dsb"] == 2 and
       aud["e"]["dc_civac"] == 2 and aud["e"]["dsb"] == 2)
    ck("A: cave_d deref = x22 @ 0/4/0x1C68/0x1C6C（守卫后）",
       sorted((x[1], x[2]) for x in aud["d"]["deref_reads"]) ==
       [("x22", "0x0"), ("x22", "0x1c68"), ("x22", "0x1c6c"), ("x22", "0x4")])
    ck("A: cave_e deref = x23 @ 0x1C6C/0xC98（守卫后）",
       sorted((x[1], x[2]) for x in aud["e"]["deref_reads"]) ==
       [("x23", "0x1c6c"), ("x23", "0xc98")])
    ck("A: 两 cave 均无栈操作（不动 SP）",
       all(not any("sp" in x for x in a["writes_regs"]) for a in aud.values()))
    ck("A: magic 常量 mov w13,#imm（cave_d 偏移 12 / cave_e 偏移 8）",
       (struct.unpack_from("<I", CAVE["d"], 12)[0] & 0x1F) == 13 and
       (struct.unpack_from("<I", CAVE["e"], 8)[0] & 0x1F) == 13)


# ================================================================ B) cave_d 有效
def test_d_valid():
    print("\n=== B) cave_d（hook D / memcpy 之后）有效现场 ===")
    m = fresh("d")
    pc = run(m, "d")
    idx = 1                                   # count=1 ⇒ idx=1
    ck("B: PC -> 原 next 0x1_1D781CD4", pc == NEXT["d"], hex(pc))
    ck("B: magic=0xBDBD", hole32(m, D["d_magic"]) == 0xBDBD,
       hex(hole32(m, D["d_magic"])))
    ck("B: count=1", hole32(m, D["d_count"]) == 1, str(hole32(m, D["d_count"])))
    ck("B: 0x840+idx*8 = x22（目标记录）", hole64(m, D["d_x22"] + idx * 8) == REC,
       hex(hole64(m, D["d_x22"] + idx * 8)))
    ck("B: 0x880+idx*8 = u64[VA 0x1_1D7820F8]（池全局指针）",
       hole64(m, D["d_glob"] + idx * 8) == GLOBAL,
       hex(hole64(m, D["d_glob"] + idx * 8)))
    ck("B: 0x8C0+idx*4 = u32[x22]", hole32(m, D["d_u0"] + idx * 4) == V_U0,
       hex(hole32(m, D["d_u0"] + idx * 4)))
    ck("B: 0x8E0+idx*4 = u32[x22+4]", hole32(m, D["d_u4"] + idx * 4) == V_U4,
       hex(hole32(m, D["d_u4"] + idx * 4)))
    ck("B: 0x900+idx*4 = u32[x22+0x1C68]（memcpy 目标首字）",
       hole32(m, D["d_u1c68"] + idx * 4) == V_1C68,
       hex(hole32(m, D["d_u1c68"] + idx * 4)))
    ck("B: 0x920+idx*4 = u32[x22+0x1C6C]（= u32[msg+4] 填充门）",
       hole32(m, D["d_u1c6c"] + idx * 4) == V_1C6C,
       hex(hole32(m, D["d_u1c6c"] + idx * 4)))
    ck("B: 重放 mov x1,#0x2200 ⇒ x1=0x2200", read_x(m, 1) == 0x2200, hex(read_x(m, 1)))
    ck("B: x22 只读保持", read_x(m, 22) == REC, hex(read_x(m, 22)))
    bad = check_keep(m, "d")
    ck("B: x0/x2-x9/x18/x19-x21/x23-x30 保持（仅 x10-x17 scratch）", not bad, str(bad[:4]))
    ck("B: SP 保持", m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("B: 只写洞 0x800..0x9FF（0x000..0x7FF 与 0xA00..0x1000 全零）",
       only_hole_range(m, HOLE_BEGIN, HOLE_END))
    ck("B: cave_d 不碰 cave_e 区 0x940..0x9FF",
       m.mem_read(HOLE + 0x940, 0xC0) == b"\0" * 0xC0)
    ck("B: 其余 7 组样本槽全 0（count=1 只覆盖组 1）",
       all((hole64(m, D["d_x22"] + i * 8) == 0 and hole64(m, D["d_glob"] + i * 8) == 0 and
            hole32(m, D["d_u0"] + i * 4) == 0 and hole32(m, D["d_u4"] + i * 4) == 0 and
            hole32(m, D["d_u1c68"] + i * 4) == 0 and hole32(m, D["d_u1c6c"] + i * 4) == 0)
           for i in range(8) if i != idx))
    ck("B: 采样源内存未被改写（只读）",
       u32(m, REC) == V_U0 and u32(m, REC + 0x1C68) == V_1C68 and
       u64(m, POOL_GLOBAL_VA) == GLOBAL)


# ================================================================ C) cave_d 守卫
def test_d_guard():
    print("\n=== C) cave_d 范围守卫 / fault-location ===")
    cases = [("x22=0", 0), ("x22=0xDEADBEEF（高 32 位 0）", 0xDEADBEEF),
             ("x22=0x1_0EFFFFFF（低于下界）", GUARD_LO - 1),
             ("x22=0x1_40000000（命中上界开区间）", GUARD_HI)]
    for name, x22 in cases:
        m = fresh("d")
        w_x(m, 22, x22)
        fault = None
        try:
            pc = run(m, "d")
        except UcError as e:
            pc, fault = None, e
        ck("C[%s]: 不 fault（守卫拦截 deref）" % name, fault is None, repr(fault))
        ck("C[%s]: PC -> 原 next" % name, pc == NEXT["d"], hex(pc or 0))
        ck("C[%s]: x22 槽 + 池全局指针槽仍无条件采样" % name,
           hole64(m, D["d_x22"] + 8) == (x22 & 0xFFFFFFFFFFFFFFFF) and
           hole64(m, D["d_glob"] + 8) == GLOBAL)
        ck("C[%s]: u32 槽全 0（未 deref）" % name,
           all(hole32(m, D["d_u0"] + i * 4) == 0 and hole32(m, D["d_u4"] + i * 4) == 0 and
               hole32(m, D["d_u1c68"] + i * 4) == 0 and hole32(m, D["d_u1c6c"] + i * 4) == 0
               for i in range(8)))
    # 窗口边界接受：0x1_0F000000（下界含）
    m = fresh("d")
    w_x(m, 22, GUARD_LO)
    try:
        pc = run(m, "d")
        ok = pc == NEXT["d"]
    except UcError:
        ok = False
    ck("C: x22=0x1_0F000000（下界含）⇒ 守卫放行并 deref", ok and
       hole32(m, D["d_u0"] + 4) == 0x0F0F0F0F and
       hole32(m, D["d_u1c68"] + 4) == 0x11112222 and
       hole32(m, D["d_u1c6c"] + 4) == 0x33334444,
       hex(hole32(m, D["d_u1c6c"] + 4)))
    # 窗口内但页未映射 ⇒ fault 在首个 deref
    m = fresh("d")
    w_x(m, 22, 0x1_20000000)
    fault = None
    try:
        run(m, "d")
    except UcError as e:
        fault = e
    ck("C: x22=0x1_20000000（窗口内、页未映射）⇒ fault（证明确实 deref）",
       fault is not None, repr(fault))
    ck("C: fault 前 magic/count/x22/全局指针已落盘",
       hole32(m, D["d_magic"]) == 0xBDBD and hole32(m, D["d_count"]) == 1 and
       hole64(m, D["d_x22"] + 8) == 0x1_20000000 and
       hole64(m, D["d_glob"] + 8) == GLOBAL)
    import build_v57 as BV
    aud = BV.audit_cave("d", CAVE["d"], CV["d"])
    first_deref = aud["deref_reads"][0][0]
    ck("C: fault PC = 首个 deref 指令（cave+0x%X）" % (first_deref * 4),
       m.reg_read(UC_ARM64_REG_PC) == CV["d"] + first_deref * 4,
       hex(m.reg_read(UC_ARM64_REG_PC)))


# ================================================================ D) cave_e 有效
def test_e_valid():
    print("\n=== D) cave_e（hook E / Begin memset 之前）有效现场 ===")
    m = fresh("e")
    pc = run(m, "e")
    idx = 1
    ck("D: PC -> 原 next 0x1_1D771518（bl memset 入口）", pc == NEXT["e"], hex(pc))
    ck("D: magic=0xBEBE", hole32(m, D["e_magic"]) == 0xBEBE,
       hex(hole32(m, D["e_magic"])))
    ck("D: count=1", hole32(m, D["e_count"]) == 1, str(hole32(m, D["e_count"])))
    ck("D: 0x980+idx*8 = x23（Begin 的 record）", hole64(m, D["e_x23"] + idx * 8) == REC2,
       hex(hole64(m, D["e_x23"] + idx * 8)))
    ck("D: 0x9C0+idx*4 = u32[x23+0x1C6C]（memset 前门值）",
       hole32(m, D["e_gate"] + idx * 4) == V_E_GATE,
       hex(hole32(m, D["e_gate"] + idx * 4)))
    ck("D: 0x9E0+idx*4 = u32[x23+0xC98]（pas[0] 交叉）",
       hole32(m, D["e_c98"] + idx * 4) == V_E_C98,
       hex(hole32(m, D["e_c98"] + idx * 4)))
    ck("D: 重放 mov x0,x23 ⇒ x0=x23", read_x(m, 0) == REC2, hex(read_x(m, 0)))
    ck("D: x23 只读保持", read_x(m, 23) == REC2, hex(read_x(m, 23)))
    bad = check_keep(m, "e")
    ck("D: x1-x9/x18-x22/x24-x30 保持（仅 x10-x17 scratch）", not bad, str(bad[:4]))
    ck("D: SP 保持", m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("D: 只写洞 0x940..0x9FF（0x000..0x93F 与 0xA00..0x1000 全零）",
       m.mem_read(HOLE, 0x940) == b"\0" * 0x940 and
       m.mem_read(HOLE + HOLE_END, 0x1000 - HOLE_END) == b"\0" * (0x1000 - HOLE_END))
    ck("D: cave_e 不碰 cave_d 区 0x800..0x93F",
       m.mem_read(HOLE + HOLE_BEGIN, 0x140) == b"\0" * 0x140)
    ck("D: 其余 7 组样本槽全 0",
       all((hole64(m, D["e_x23"] + i * 8) == 0 and
            hole32(m, D["e_gate"] + i * 4) == 0 and
            hole32(m, D["e_c98"] + i * 4) == 0) for i in range(8) if i != idx))
    ck("D: 采样源内存未被改写（只读）",
       u32(m, REC2 + 0x1C6C) == V_E_GATE and u32(m, REC2 + 0xC98) == V_E_C98)


# ================================================================ E) cave_e 守卫
def test_e_guard():
    print("\n=== E) cave_e 范围守卫 / fault-location ===")
    cases = [("x23=0", 0), ("x23=0xDEADBEEF", 0xDEADBEEF),
             ("x23=0x1_0EFFFFFF（低于下界）", GUARD_LO - 1),
             ("x23=0x1_40000000（命中上界开区间）", GUARD_HI)]
    for name, x23 in cases:
        m = fresh("e")
        w_x(m, 23, x23)
        fault = None
        try:
            pc = run(m, "e")
        except UcError as e:
            pc, fault = None, e
        ck("E[%s]: 不 fault + PC=原 next" % name, fault is None and pc == NEXT["e"],
           repr(fault))
        ck("E[%s]: x23 槽无条件采样 / gate+c98 槽=0（未 deref）" % name,
           hole64(m, D["e_x23"] + 8) == (x23 & 0xFFFFFFFFFFFFFFFF) and
           hole32(m, D["e_gate"] + 8) == 0 and hole32(m, D["e_c98"] + 8) == 0)
    # 窗口边界接受：0x1_0F000000（下界含）
    m = fresh("e")
    w_x(m, 23, GUARD_LO)
    try:
        pc = run(m, "e")
        ok = pc == NEXT["e"]
    except UcError:
        ok = False
    ck("E: x23=0x1_0F000000（下界含）⇒ 守卫放行并 deref", ok and
       hole32(m, D["e_gate"] + 4) == 0x33334444, hex(hole32(m, D["e_gate"] + 4)))
    # 窗口内但页未映射 ⇒ fault
    m = fresh("e")
    w_x(m, 23, 0x1_20000000)
    fault = None
    try:
        run(m, "e")
    except UcError as e:
        fault = e
    ck("E: x23=0x1_20000000（窗口内、页未映射）⇒ fault（证明确实 deref）",
       fault is not None, repr(fault))
    ck("E: fault 前 magic/count/x23 已落盘",
       hole32(m, D["e_magic"]) == 0xBEBE and hole32(m, D["e_count"]) == 1 and
       hole64(m, D["e_x23"] + 8) == 0x1_20000000)


# ================================================================ F) 轮转 / 互不污染
def test_rotation_and_isolation():
    print("\n=== F) 槽轮转 / 两 cave 互不污染 ===")
    # cave_d 8 次轮转：第 j 次 count=j ⇒ idx=j&7
    m = fresh("d")
    for j in range(1, 9):
        w32(m, REC + 0x1C6C, 0x20450000 + j)
        run(m, "d")
    ck("F: cave_d 8 次 ⇒ count=8", hole32(m, D["d_count"]) == 8,
       str(hole32(m, D["d_count"])))
    ck("F: 第 j 次写组 j&7（8 组 x22 全 = REC）",
       all(hole64(m, D["d_x22"] + i * 8) == REC for i in range(8)))
    ck("F: 第 j 次写组 j&7（8 组 u1c6c = 0x20450000+j）",
       all(hole32(m, D["d_u1c6c"] + (j & 7) * 4) == 0x20450000 + j for j in range(1, 9)),
       str([hex(hole32(m, D["d_u1c6c"] + i * 4)) for i in range(8)]))
    w32(m, REC + 0x1C6C, 0x20450009)
    run(m, "d")                                  # 第 9 次 count=9 ⇒ idx=1 覆盖
    ck("F: 第 9 次 count=9 ⇒ idx1 覆盖、组 0 保留第 8 次",
       hole32(m, D["d_count"]) == 9 and
       hole32(m, D["d_u1c6c"] + 4) == 0x20450009 and
       hole32(m, D["d_u1c6c"] + 0) == 0x20450008)
    # cave_e 8 次轮转
    m = fresh("e")
    for j in range(1, 9):
        w32(m, REC2 + 0x1C6C, 0x33000000 + j)
        run(m, "e")
    ck("F: cave_e 8 次 ⇒ count=8", hole32(m, D["e_count"]) == 8)
    ck("F: cave_e 第 j 次写组 j&7",
       all(hole32(m, D["e_gate"] + (j & 7) * 4) == 0x33000000 + j for j in range(1, 9)),
       str([hex(hole32(m, D["e_gate"] + i * 4)) for i in range(8)]))
    # 两 cave 同内存连跑
    m = fresh("d")
    w_x(m, 23, REC2)
    run(m, "d")
    run(m, "e")
    ck("F: 同内存连跑：两 magic / 两 count 独立",
       (hole32(m, D["d_magic"]), hole32(m, D["e_magic"])) == (0xBDBD, 0xBEBE) and
       (hole32(m, D["d_count"]), hole32(m, D["e_count"])) == (1, 1))
    ck("F: 连跑后 cave_d 组 1 与 cave_e 组 1 各自正确",
       hole64(m, D["d_x22"] + 8) == REC and hole64(m, D["e_x23"] + 8) == REC2 and
       hole32(m, D["d_u1c6c"] + 4) == V_1C6C and
       hole32(m, D["e_gate"] + 4) == V_E_GATE)
    ck("F: 洞 0x000..0x7FF 全程不写", m.mem_read(HOLE, HOLE_BEGIN) == b"\0" * HOLE_BEGIN)
    ck("F: 洞 0xA00..0x1000 全程不写",
       m.mem_read(HOLE + HOLE_END, 0x1000 - HOLE_END) == b"\0" * (0x1000 - HOLE_END))
    ck("F: 洞 0x808..0x83F（D idx 槽）与 0x948..0x97F（E idx 槽）保持零（未用字段）",
       m.mem_read(HOLE + 0x808, 0x38) == b"\0" * 0x38 and
       m.mem_read(HOLE + 0x948, 0x38) == b"\0" * 0x38)


def main():
    test_package()
    test_d_valid()
    test_d_guard()
    test_e_valid()
    test_e_guard()
    test_rotation_and_isolation()
    print("\n" + "=" * 64)
    print("PASS %d / FAIL %d（共 %d 断言）" % (len(PASS), len(FAIL), len(PASS) + len(FAIL)))
    if FAIL:
        print("FAIL 列表：")
        for n in FAIL:
            print("  -", n)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

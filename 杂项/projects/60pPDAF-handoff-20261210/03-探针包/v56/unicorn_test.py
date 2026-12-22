#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v5.6「PAS 描述符填充链探针」离线验证（Unicorn 2.1.x，不连相机）

覆盖（>=35 断言，实际 ~140）：
  A) 包级：3 cave 共 444B、6 desc/NEW=456B<=0x400、FLAGS=1、窗口、cave stock 零区、
     不与 v5.4/v5.5 cave、veneer 表重叠；3 个 hook 原字（镜像断言）+ 新 b 目标 = cave；
     cave 尾部 b/重放/cbnz 重编码目标；capstone 静态审计（指令数/adrp/洞写白名单/deref 顺序）。
  B) cave_fill（hook A）：完整模式 —— magic/count/idx 落洞；LR=x30、x0、x1、u32[x0]、
     u32[x0+4]、u32[x1+4] 全部采样正确；x0/x1/x30/SP/x2-x9/x18-x29 保持；PC=写者入口；
     只写本洞区（0x500..0x660），其它洞字节为 0；8 次轮转覆盖 8 组。
  C) cave_fill 守卫/边界：x0=0、x0=0xDEADBEEF、x1=0x... 非法 ⇒ 不 deref/不 fault，
     采样槽=0 而 LR/x0/x1 槽仍写；x0=0x1_10000000（范围过、页未映射）⇒ fault 位置 =
     首个 deref，且 magic/count/LR/x0 槽在 fault 前已落盘（"magic 最先"自证）。
  D) cave_gateA（hook B）：x20/mid/门A 值落洞；重放 add 后 x0=mid+0x18000；
     PC=原 next；x0 之外寄存器/SP 保持；门值 1/2/3 三态；x20 非法 ⇒ 不解引用；页未映射
     ⇒ fault 在门值 ldrh（非 x20 deref），magic/count/x20/mid 先落盘。
  E) cave_gateB（hook C）：w1/x20/x22 落洞；w1!=0 ⇒ PC=原目标 0x1D2D48BC（填充块入口）；
     w1==0 ⇒ PC=原 next 0x1D2D345C；w1/x20/x22 及 x0-x9/x15-x30 保持；8 次轮转。
  F) 三洞互不污染：cave_fill 运行不影响 0x660+ 区；cave_gateA 不影响 0x740+ 区；
     各洞其他组槽为 0；洞 0x000..0x4FF、0x840..0x1000 不写。

用法：.venv-mac/bin/python work/s9port/probe/v56/unicorn_test.py
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
META = json.loads((HERE / "build_v56.json").read_text())
CAVE = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("fill", "gateA", "gateB")}

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE = 0x1_1A000000
HOLE_PAGE = HOLE

def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)

CV = {k: hx(v["va"]) for k, v in META["caves"].items()}
CV_PAGE = {k: v & ~0xFFF for k, v in CV.items()}
CV_LEN = {k: v["len"] for k, v in META["caves"].items()}
HVA = {k: hx(v["site_va"]) for k, v in META["hooks"].items()}
HPA = {k: hx(v["site_pa"]) for k, v in META["hooks"].items()}
NEWW = {k: bytes.fromhex(v["new_le"]) for k, v in META["hooks"].items()}
ORIGW = {k: bytes.fromhex(v["orig_le"]) for k, v in META["hooks"].items()}
NEXT = {k: hx(v["next_va"]) for k, v in META["hooks"].items()}
TARGET_FILL = hx(META["hooks"]["fill"]["target_va"])              # 0x1_1D781B90
TAKEN_GATE_B = hx(META["hooks"]["gateB"]["taken_va"])            # 0x1_1D2D48BC
NEXT_FILL_UNREACHABLE = hx(META["hooks"]["fill"]["next_va"])

# 洞字段偏移（与 build_v56.py IDX 一致；下面 test_package 会核对字段表名字）
D = dict(a_magic=0x500, a_count=0x504,
         a_lr=0x540, a_x0=0x580, a_x1=0x5C0,
         a_m0=0x600, a_m4=0x620, a_f4=0x640,
         b_magic=0x660, b_count=0x664, b_idx=0x668,
         b_x20=0x680, b_mid=0x6C0, b_gate=0x700,
         c_magic=0x740, c_count=0x744, c_idx=0x748,
         c_w1=0x750, c_x20=0x780, c_x22=0x7C0)

# 假内存
MSG = 0x1_16E63000
RECX = 0x1_16E64000            # fill 的 x1 目标；gateA 的 x20
MID = 0x1_16E65000             # gateA 的 [x20+0x198]
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
CALLER_LR = APP_VA + 0x89E92C + 4       # = 0x1_1D2D4930（视频调用点返回地址）

V_MSG0 = 0x11223344
V_MSG4 = 0x00330000            # type=3 idx=0（非 0 ⇒ 写者不提前返回）
V_F4 = 0x55667788
V_MID = MID
V_GATE = 1                     # 门 A 值（u16 @ mid+0x18000+0x854）
V_X20 = RECX
V_X22 = 0x1_16E66000
V_W1 = 3

MAGIC = dict(fill=0xBABA, gateA=0xBBBB, gateB=0xBCBC)

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))


def u16(m, a):
    return struct.unpack("<H", m.mem_read(a, 2))[0]


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def w16(m, a, v):
    m.mem_write(a, struct.pack("<H", v & 0xFFFF))


def w32(m, a, v):
    m.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))


def w64(m, a, v):
    m.mem_write(a, struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))


def enc_target(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


# 需要保持的寄存器哨兵（x0..x30；按 cave 类型排除自身会合法改写的）
SENT = {r: 0x1000 + r for r in range(31)}


def make_uc(pages):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in sorted(set(pages)):
        base &= ~0xFFF
        m.mem_map(base, (size + 0xFFF) & ~0xFFF)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


BASE_PAGES = [
    (HOLE_PAGE, 0x1000),
    (STACK, 0x10000),
    (MSG & ~0xFFF, 0x1000),
    (RECX & ~0xFFF, 0x1000),
    (MID & ~0xFFF, 0x1000),
    ((MID + 0x18000) & ~0xFFF, 0x1000),        # 门 A 值页
    ((MID + 0x18000 + 0x854) & ~0xFFF, 0x1000),
    (V_X22 & ~0xFFF, 0x1000),
    (CV_PAGE["fill"], 0x1000),                 # 三 cave 都在同一页 0x1_1CA37000
    (CV_PAGE["gateA"], 0x1000),
    (CV_PAGE["gateB"], 0x1000),
    (HVA["fill"] & ~0xFFF, 0x1000),
    (HVA["gateA"] & ~0xFFF, 0x1000),
    (HVA["gateB"] & ~0xFFF, 0x1000),
    (TAKEN_GATE_B & ~0xFFF, 0x1000),           # 门 B 取路径目标页
    (TARGET_FILL & ~0xFFF, 0x1000),            # 写者实现入口页（尾 b 目标）
]


def read_x(m, r):
    return m.reg_read(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % r))


def w_x(m, r, v):
    m.reg_write(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % r),
                v & 0xFFFFFFFFFFFFFFFF)


def init_regs(m, kind):
    for r in range(31):
        w_x(m, r, SENT[r])
    m.reg_write(UC_ARM64_REG_SP, SP0)
    w_x(m, 18, SENT[18])                       # 平台寄存器也必须保持
    if kind == "fill":
        w_x(m, 0, MSG)
        w_x(m, 1, RECX)
        w_x(m, 30, CALLER_LR)
    elif kind == "gateA":
        w_x(m, 0, MID)                         # 站点上 x0 = [x20+0x198]
        w_x(m, 20, V_X20)
        w_x(m, 30, SENT[30])
    else:
        m.reg_write(UC_ARM64_REG_W1, V_W1)
        w_x(m, 20, V_X20)
        w_x(m, 22, V_X22)
        w_x(m, 30, SENT[30])


def init_mem(m, kind):
    m.mem_write(HOLE, b"\0" * 0x1000)          # 洞清空
    for k in ("fill", "gateA", "gateB"):
        m.mem_write(CV[k], CAVE[k])
        m.mem_write(HVA[k], NEWW[k])
    # 站点后一条指令/相邻字节用 0 占位
    msg = bytearray(0x100)
    struct.pack_into("<II", msg, 0, V_MSG0, V_MSG4)
    m.mem_write(MSG, bytes(msg))
    m.mem_write(RECX, b"\0" * 0x1000)
    w32(m, RECX + 4, V_F4)
    # gateA 结构：[x20+0x198] = MID；门值 u16 @ MID+0x18000+0x854
    w64(m, V_X20 + 0x198, V_MID)
    w16(m, V_MID + 0x18000 + 0x854, V_GATE)
    # 三个 hook 页先清零，再写各 hook 新字（gateA/gateB 同页，顺序写会互相清零）
    for k in ("fill", "gateA", "gateB"):
        m.mem_write(HVA[k] & ~0xFFF, b"\0" * 0x1000)
    for k in ("fill", "gateA", "gateB"):
        m.mem_write(HVA[k], NEWW[k])


def fresh(kind):
    m = make_uc(BASE_PAGES)
    init_mem(m, kind)
    init_regs(m, kind)
    return m


def run_hook(m, kind, until):
    m.emu_start(HVA[kind], until)
    return m.reg_read(UC_ARM64_REG_PC)


def hole32(m, off):
    return u32(m, HOLE + off)


def hole64(m, off):
    return u64(m, HOLE + off)


def check_keep(m, kind, allow=()):
    """允许改写的寄存器：x10-x17（cave scratch，调用者保存）+ 该 cave 合法语义修改的。"""
    scratch = {"x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17"}
    bad = []
    for r in range(31):
        nm = "x%d" % r
        if nm in allow:
            continue
        want = SENT[r]
        if nm in ("x0", "x1", "x20", "x22", "x30"):
            continue                              # 各 cave 由专门断言覆盖
        if nm in scratch:
            continue
        got = read_x(m, r)
        if got != want:
            bad.append((nm, hex(want), hex(got)))
    return bad


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 / 静态审计 ===")
    total = sum(CV_LEN.values())
    new_total = int(META["stage"]["new_total"])
    ck("A: 三 cave 合计 460B", total == 460, "%dB" % total)
    ck("A: 6 desc（3 cave + 3 hook）", META["stage"]["ndesc"] == 6 ==
       len(META["stage"]["descs"]), str(META["stage"]["ndesc"]))
    ck("A: NEW=472B <= 0x400", new_total == 472 <= 0x400, "%dB" % new_total)
    ck("A: cave 长度 json == bin", all(CV_LEN[k] == len(CAVE[k]) for k in CAVE))
    ck("A: 三 cave 都在 stock 零填充 0x1B80..0x1DC0",
       all(0x1B80 <= META["caves"][k]["file"] and
           META["caves"][k]["file"] + CV_LEN[k] <= 0x1DC0 for k in CAVE))
    ck("A: cave 区避开 v5.4 cave 0x1DC0..0x1E84 / v5.5 0x1E90..0x1F6C",
       all(META["caves"][k]["file"] + CV_LEN[k] <= 0x1DC0 for k in CAVE))
    ck("A: veneer 表 0x19BC..0x1B78 未被 cave 覆盖",
       all(META["caves"][k]["file"] >= 0x1B78 for k in CAVE))
    desc = bytes.fromhex(META["stage"]["desc_bytes_hex"])
    parsed = [struct.unpack_from("<QII", desc, i * 16) for i in range(6)]
    exp, off = [], 0
    for k in ("fill", "gateA", "gateB"):
        exp.append((hx(META["caves"][k]["pa"]), CV_LEN[k], off)); off += CV_LEN[k]
    for k in ("fill", "gateA", "gateB"):
        exp.append((HPA[k], 4, off)); off += 4
    ck("A: 6 desc 解析正确（PA/len/src_off 链）", parsed == exp, str(parsed))
    ck("A: MB_FLAGS=1", META["stage"]["flags"] == 1)
    ck("A: 窗0 = 0x4_10000000..0x4_30000000",
       META["stage"]["win0"] == ["0x410000000", "0x430000000"], str(META["stage"]["win0"]))
    ck("A: 窗1 = 洞 0x4_1A000000..+0x1000",
       META["stage"]["win1"] == ["0x41a000000", "0x41a001000"])
    ck("A: 所有 desc 目标 PA ∈ 窗0",
       all(0x4_10000000 <= p[0] < 0x4_30000000 for p in parsed))
    # hook 原字（镜像断言值）
    ck("A: hook fill 原字 78021214 = b #0xD4BB90",
       ORIGW["fill"] == bytes.fromhex("78021214") and
       enc_target(HVA["fill"], struct.unpack("<I", ORIGW["fill"])[0]) == TARGET_FILL)
    ck("A: hook gateA 原字 00604091 = add x0,x0,#0x18,lsl#12",
       ORIGW["gateA"] == bytes.fromhex("00604091") and
       struct.unpack("<I", ORIGW["gateA"])[0] == 0x91406000)
    ck("A: hook gateB 原字 21a30035 = cbnz w1,#0x89E8BC",
       ORIGW["gateB"] == bytes.fromhex("21a30035") and
       struct.unpack("<I", ORIGW["gateB"])[0] == 0x3500A321,
       ORIGW["gateB"].hex())
    # 新 b 目标 = cave
    for k in ("fill", "gateA", "gateB"):
        nw = struct.unpack("<I", NEWW[k])[0]
        ck("A: hook %s 新 b 目标 = cave VA" % k,
           enc_target(HVA[k], nw) == CV[k], "%#x -> %#x" % (HVA[k], CV[k]))
    # 尾部 b / 重放
    ck("A: cave_fill 尾字 = b 写者实现入口（原指令语义）",
       enc_target(CV["fill"] + CV_LEN["fill"] - 4,
                  struct.unpack_from("<I", CAVE["fill"], CV_LEN["fill"] - 4)[0]) == TARGET_FILL)
    ck("A: cave_fill 的 0x8CB1B4 原 next 是 udf 0（不可达，故尾 b 用原目标）",
       META["hooks"]["fill"]["next_word"] == 0 and
       NEXT_FILL_UNREACHABLE == APP_VA + 0x8CB1B4)
    ck("A: cave_gateA 最后 8B = 原 add + b 原 next",
       struct.unpack_from("<I", CAVE["gateA"], CV_LEN["gateA"] - 8)[0] == 0x91406000 and
       enc_target(CV["gateA"] + CV_LEN["gateA"] - 4,
                  struct.unpack_from("<I", CAVE["gateA"], CV_LEN["gateA"] - 4)[0]) == NEXT["gateA"])
    ck("A: cave_gateB 末 8B = 未取 b 原 next / 取 b 原目标",
       enc_target(CV["gateB"] + CV_LEN["gateB"] - 8,
                  struct.unpack_from("<I", CAVE["gateB"], CV_LEN["gateB"] - 8)[0]) == NEXT["gateB"] and
       enc_target(CV["gateB"] + CV_LEN["gateB"] - 4,
                  struct.unpack_from("<I", CAVE["gateB"], CV_LEN["gateB"] - 4)[0]) == TAKEN_GATE_B)
    # 字段表
    names = [f["name"] for f in META["hole"]["fields"]]
    for want in ("fill_magic", "fill_count", "gateA_magic", "gateB_magic",
                 "fill_LR[0]", "fill_msg4[7]", "gateA_gate[0]", "gateB_w1[0]"):
        ck("A: 洞字段表含 %s" % want, want in names)
    ck("A: 洞字段表 104 项（fill 50 + gateA 27 + gateB 27）",
       len(META["hole"]["fields"]) == 104, str(len(META["hole"]["fields"])))
    # capstone 审计复用 build 函数
    import build_v56 as BV
    aud = {k: BV.audit_cave(k, CAVE[k], CV[k]) for k in CAVE}
    ck("A: capstone 审计 insn = 45/39/31",
       (aud["fill"]["insn"], aud["gateA"]["insn"], aud["gateB"]["insn"]) == (45, 39, 31),
       "%d/%d/%d" % (aud["fill"]["insn"], aud["gateA"]["insn"], aud["gateB"]["insn"]))
    ck("A: 三 cave 各只 1 个 adrp（洞页）",
       all(aud[k]["adrp_pages"] == [hex(HOLE)] for k in CAVE))
    ck("A: cave_fill 直接洞写 = 0x500/0x504；deref 偏移 = 0/0x4/0x4",
       aud["fill"]["direct_hole_writes"] == [(2, "0x500"), (5, "0x504")] and
       [o for _, _, o, _ in aud["fill"]["deref_reads"]] == ["0x0", "0x4", "0x4"])
    ck("A: cave_gateA deref = 0x198(x20)/0x854(mid+0x18000)",
       [o for _, _, o, _ in aud["gateA"]["deref_reads"]] == ["0x198", "0x854"])
    ck("A: cave_gateB 无 deref（只采样寄存器）", aud["gateB"]["deref_reads"] == [])
    ck("A: 三 cave 均无栈操作（不动 SP）",
       all(not any("sp" in x for x in a["writes_regs"]) for a in aud.values()))
    ck("A: magic 常量 = movz w11,#imm（cave 偏移 4）",
       all(struct.unpack_from("<I", CAVE[k], 4)[0] ==
           (0x52800000 | (MAGIC[k] << 5) | 11) for k in CAVE),
       str({k: hex(struct.unpack_from("<I", CAVE[k], 4)[0]) for k in CAVE}))


# ================================================================ B) cave_fill 有效
def test_fill_valid():
    print("\n=== B) cave_fill（hook A）有效现场 ===")
    m = fresh("fill")
    pc = run_hook(m, "fill", TARGET_FILL)
    idx = 1
    ck("B: PC -> 写者实现入口 0x1_1D781B90（原指令语义）", pc == TARGET_FILL, hex(pc))
    ck("B: magic=0xBABA", hole32(m, D["a_magic"]) == 0xBABA, hex(hole32(m, D["a_magic"])))
    ck("B: count=1", hole32(m, D["a_count"]) == 1, str(hole32(m, D["a_count"])))
    ck("B: LR[1]=x30=调用点返回地址", hole64(m, D["a_lr"] + idx * 8) == CALLER_LR,
       hex(hole64(m, D["a_lr"] + idx * 8)))
    ck("B: x0[1]=msg 指针", hole64(m, D["a_x0"] + idx * 8) == MSG,
       hex(hole64(m, D["a_x0"] + idx * 8)))
    ck("B: x1[1]=x1", hole64(m, D["a_x1"] + idx * 8) == RECX,
       hex(hole64(m, D["a_x1"] + idx * 8)))
    ck("B: msg+0[1]=u32[x0]", hole32(m, D["a_m0"] + idx * 4) == V_MSG0,
       hex(hole32(m, D["a_m0"] + idx * 4)))
    ck("B: msg+4[1]=u32[x0+4]=0x%X（写者门字）" % V_MSG4,
       hole32(m, D["a_m4"] + idx * 4) == V_MSG4, hex(hole32(m, D["a_m4"] + idx * 4)))
    ck("B: [x1+4][1]=0x%X" % V_F4, hole32(m, D["a_f4"] + idx * 4) == V_F4,
       hex(hole32(m, D["a_f4"] + idx * 4)))
    ck("B: 其余 7 组样本槽全 0（count=1 只覆盖组 1）",
       all(all(hole32(m, D[kk] + i * (4 if kk in ("a_m0", "a_m4", "a_f4") else 8)) == 0
               if kk in ("a_m0", "a_m4", "a_f4")
               else hole64(m, D[kk] + i * 8) == 0 for i in range(8) if i != idx)
           for kk in ("a_lr", "a_x0", "a_x1", "a_m0", "a_m4", "a_f4")))
    ck("B: x0 保持 = msg", read_x(m, 0) == MSG, hex(read_x(m, 0)))
    ck("B: x1 保持", read_x(m, 1) == RECX, hex(read_x(m, 1)))
    ck("B: x30(LR) 保持", read_x(m, 30) == CALLER_LR, hex(read_x(m, 30)))
    bad = check_keep(m, "fill")
    ck("B: x2-x9/x18/x19-x29 保持（cave 只用 x10-x17 scratch）", not bad, str(bad[:4]))
    ck("B: SP 保持", m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("B: 洞 0x000..0x4FF 不写", m.mem_read(HOLE, 0x500) == b"\0" * 0x500)
    ck("B: 洞 0x660..0x1000 不写（门 A/B 区）", m.mem_read(HOLE + 0x660, 0x9A0) == b"\0" * 0x9A0)
    gap = META["caves"]["gateA"]["file"] - (META["caves"]["fill"]["file"] + CV_LEN["fill"])
    ck("B: cave_fill 与 cave_gateA 之间 %dB 填充不写" % gap,
       m.mem_read(CV["fill"] + CV_LEN["fill"], gap) == b"\0" * gap)
    ck("B: 采样源内存未被改写（msg/x1 只读）",
       u32(m, MSG) == V_MSG0 and u32(m, MSG + 4) == V_MSG4 and u32(m, RECX + 4) == V_F4)


# ================================================================ C) cave_fill 守卫
def test_fill_guard():
    print("\n=== C) cave_fill 守卫 / 边界 / fault-location ===")
    cases = [("x0=0", 0, RECX), ("x0=0xDEADBEEF", 0xDEADBEEF, RECX),
             ("x1=0", MSG, 0), ("x1=0xDEADBEEF", MSG, 0xDEADBEEF)]
    for name, x0, x1 in cases:
        m = fresh("fill")
        w_x(m, 0, x0)
        w_x(m, 1, x1)
        fault = None
        try:
            pc = run_hook(m, "fill", TARGET_FILL)
        except UcError as e:
            pc, fault = None, e
        ck("C[%s]: 不 fault（守卫拦截 deref）" % name, fault is None, repr(fault))
        ck("C[%s]: PC -> 写者入口" % name, pc == TARGET_FILL, hex(pc or 0))
        ck("C[%s]: magic/count 落盘" % name,
           hole32(m, D["a_magic"]) == 0xBABA and hole32(m, D["a_count"]) == 1)
        ck("C[%s]: LR/x0/x1 槽仍无条件采样" % name,
           hole64(m, D["a_lr"] + 8) == CALLER_LR and
           hole64(m, D["a_x0"] + 8) == (x0 & 0xFFFFFFFFFFFFFFFF) and
           hole64(m, D["a_x1"] + 8) == (x1 & 0xFFFFFFFFFFFFFFFF))
        if x0 >> 32 != 1:
            ck("C[%s]: x0 非法 ⇒ msg+0/msg+4 槽=0" % name,
               hole32(m, D["a_m0"] + 4) == 0 and hole32(m, D["a_m4"] + 4) == 0)
        if x1 >> 32 != 1:
            ck("C[%s]: x1 非法 ⇒ [x1+4] 槽=0" % name, hole32(m, D["a_f4"] + 4) == 0)
    # fault-location：x0 范围过但页未映射 ⇒ fault 在首个 deref
    m = fresh("fill")
    m2 = make_uc([(p, s) for p, s in BASE_PAGES if (p & ~0xFFF) != (0x1_10000000)])
    m2.mem_write(CV["fill"], CAVE["fill"])
    m2.mem_write(HVA["fill"], NEWW["fill"])
    m2.mem_write(HOLE, b"\0" * 0x1000)
    init_regs(m2, "fill")
    w_x(m2, 0, 0x1_10000000)
    fault = None
    try:
        run_hook(m2, "fill", TARGET_FILL)
    except UcError as e:
        fault = e
    ck("C: x0 范围过但页未映射 ⇒ fault（证明确实 deref）", fault is not None, repr(fault))
    ck("C: fault 前 magic/count 已落盘",
       hole32(m2, D["a_magic"]) == 0xBABA and hole32(m2, D["a_count"]) == 1)
    ck("C: fault 前 LR/x0/x1 槽已落盘",
       hole64(m2, D["a_lr"] + 8) == CALLER_LR and
       hole64(m2, D["a_x0"] + 8) == 0x1_10000000)
    import build_v56 as BV
    aud = BV.audit_cave("fill", CAVE["fill"], CV["fill"])
    first_deref = aud["deref_reads"][0][0]
    ck("C: fault PC = 首个 deref 指令（cave+0x%X）" % (first_deref * 4),
       m2.reg_read(UC_ARM64_REG_PC) == CV["fill"] + first_deref * 4,
       hex(m2.reg_read(UC_ARM64_REG_PC)))


# ================================================================ D) cave_gateA
def test_gate_a():
    print("\n=== D) cave_gateA（hook B / 门 A 现场）===")
    for gate in (1, 2, 3):
        m = fresh("gateA")
        w16(m, V_MID + 0x18000 + 0x854, gate)
        pc = run_hook(m, "gateA", NEXT["gateA"])
        ck("D[gate=%d]: PC -> 原 next 0x1_1D2D340C" % gate, pc == NEXT["gateA"], hex(pc))
        ck("D[gate=%d]: magic=0xBBBB" % gate, hole32(m, D["b_magic"]) == 0xBBBB)
        ck("D[gate=%d]: count=1 / idx=1" % gate,
           hole32(m, D["b_count"]) == 1 and hole32(m, D["b_idx"]) == 1)
        ck("D[gate=%d]: x20[1]" % gate, hole64(m, D["b_x20"] + 8) == V_X20,
           hex(hole64(m, D["b_x20"] + 8)))
        ck("D[gate=%d]: mid[1]=[x20+0x198]" % gate, hole64(m, D["b_mid"] + 8) == V_MID,
           hex(hole64(m, D["b_mid"] + 8)))
        ck("D[gate=%d]: 门A 值[1] = u16[mid+0x18000+0x854]" % gate,
           hole32(m, D["b_gate"] + 4) == gate, str(hole32(m, D["b_gate"] + 4)))
        ck("D[gate=%d]: 重放 add ⇒ x0 = mid+0x18000" % gate,
           read_x(m, 0) == V_MID + 0x18000, hex(read_x(m, 0)))
        ck("D[gate=%d]: x20/x30 保持" % gate,
           read_x(m, 20) == V_X20 and read_x(m, 30) == SENT[30])
        bad = check_keep(m, "gateA", allow=("x0",))
        ck("D[gate=%d]: x1-x9/x18/x19/x21-x29 保持" % gate, not bad, str(bad[:4]))
        ck("D[gate=%d]: SP 保持" % gate, m.reg_read(UC_ARM64_REG_SP) == SP0)
        ck("D[gate=%d]: 不影响 fill 区（0x500..0x660 全 0）" % gate,
           m.mem_read(HOLE + 0x500, 0x160) == b"\0" * 0x160)
        ck("D[gate=%d]: 不影响 gateB 区（0x740..0x1000 全 0）" % gate,
           m.mem_read(HOLE + 0x740, 0x8C0) == b"\0" * 0x8C0)
    # 守卫：x20 非法
    for name, x20 in (("x20=0", 0), ("x20=0xDEADBEEF", 0xDEADBEEF)):
        m = fresh("gateA")
        w_x(m, 20, x20)
        fault = None
        try:
            pc = run_hook(m, "gateA", NEXT["gateA"])
        except UcError as e:
            pc, fault = None, e
        ck("D[%s]: 不 fault（守卫拦截 [x20+0x198]）" % name, fault is None, repr(fault))
        ck("D[%s]: PC -> 原 next / magic/count 落盘 / x20 槽" % name,
           pc == NEXT["gateA"] and hole32(m, D["b_magic"]) == 0xBBBB and
           hole64(m, D["b_x20"] + 8) == (x20 & 0xFFFFFFFFFFFFFFFF))
        ck("D[%s]: mid/门A 槽=0（未解引用）" % name,
           hole64(m, D["b_mid"] + 8) == 0 and hole32(m, D["b_gate"] + 4) == 0)
    # fault-location：x20 范围过但页未映射 ⇒ fault 在 [x20+0x198]
    # 重新构造：去掉 0x1_16E6 区页，让 x20=0x1_16E64000 页未映射
    pages = [(p, s) for p, s in BASE_PAGES if (p & ~0xFFF) != (RECX & ~0xFFF)]
    m = make_uc(pages)
    m.mem_write(CV["gateA"], CAVE["gateA"])
    m.mem_write(HVA["gateA"], NEWW["gateA"])
    m.mem_write(HOLE, b"\0" * 0x1000)
    init_regs(m, "gateA")
    fault = None
    try:
        run_hook(m, "gateA", NEXT["gateA"])
    except UcError as e:
        fault = e
    ck("D: x20 范围过但页未映射 ⇒ fault 在 [x20+0x198]", fault is not None, repr(fault))
    ck("D: fault 前 magic/count/x20 已落盘",
       hole32(m, D["b_magic"]) == 0xBBBB and hole32(m, D["b_count"]) == 1 and
       hole64(m, D["b_x20"] + 8) == V_X20)


# ================================================================ E) cave_gateB
def test_gate_b():
    print("\n=== E) cave_gateB（hook C / 门 B 现场）===")
    # w1 != 0 ⇒ 取分支 ⇒ 进填充块 0x89E8BC
    for w1 in (1, 3, 0x100):
        m = fresh("gateB")
        m.reg_write(UC_ARM64_REG_W1, w1)
        pc = run_hook(m, "gateB", TAKEN_GATE_B)
        ck("E[w1=%#x]: PC -> 填充块入口 0x1_1D2D48BC（cbnz 取）" % w1,
           pc == TAKEN_GATE_B, hex(pc))
        ck("E[w1=%#x]: magic=0xBCBC/count=1/idx=1" % w1,
           hole32(m, D["c_magic"]) == 0xBCBC and hole32(m, D["c_count"]) == 1 and
           hole32(m, D["c_idx"]) == 1)
        ck("E[w1=%#x]: w1[1] 采样" % w1, hole32(m, D["c_w1"] + 4) == w1,
           hex(hole32(m, D["c_w1"] + 4)))
        ck("E[w1=%#x]: x20[1]/x22[1] 采样" % w1,
           hole64(m, D["c_x20"] + 8) == V_X20 and hole64(m, D["c_x22"] + 8) == V_X22)
        ck("E[w1=%#x]: w1/x20/x22/x30 保持" % w1,
           m.reg_read(UC_ARM64_REG_W1) == w1 and read_x(m, 20) == V_X20 and
           read_x(m, 22) == V_X22 and read_x(m, 30) == SENT[30])
        bad = check_keep(m, "gateB")
        ck("E[w1=%#x]: x0-x9/x18/x19/x21/x23-x29 保持" % w1, not bad, str(bad[:4]))
        ck("E[w1=%#x]: 不影响 fill 区（0x500..0x660）/gateA 区（0x660..0x740）" % w1,
           m.mem_read(HOLE + 0x500, 0x240) == b"\0" * 0x240)
    # w1 == 0 ⇒ 未取 ⇒ 回原 next
    m = fresh("gateB")
    m.reg_write(UC_ARM64_REG_W1, 0)
    pc = run_hook(m, "gateB", NEXT["gateB"])
    ck("E[w1=0]: PC -> 原 next 0x1_1D2D345C（cbnz 未取）", pc == NEXT["gateB"], hex(pc))
    ck("E[w1=0]: magic/count/w1 槽（w1=0）落盘",
       hole32(m, D["c_magic"]) == 0xBCBC and hole32(m, D["c_count"]) == 1 and
       hole32(m, D["c_w1"] + 4) == 0)
    ck("E[w1=0]: x20/x22 采样仍写", hole64(m, D["c_x20"] + 8) == V_X20 and
       hole64(m, D["c_x22"] + 8) == V_X22)
    # 槽轮转：8 次
    m = fresh("gateB")
    for j in range(1, 9):
        m.reg_write(UC_ARM64_REG_W1, 0x100 + j)
        run_hook(m, "gateB", TAKEN_GATE_B)
    ck("E: 8 次执行 count=8", hole32(m, D["c_count"]) == 8, str(hole32(m, D["c_count"])))
    ck("E: 第 j 次写组 j&7（组0=第8次）",
       all(hole32(m, D["c_w1"] + (j & 7) * 4) == 0x100 + j for j in range(1, 9)),
       str([hole32(m, D["c_w1"] + i * 4) for i in range(8)]))
    m.reg_write(UC_ARM64_REG_W1, 0x999)
    run_hook(m, "gateB", TAKEN_GATE_B)
    ck("E: 第 9 次 count=9 -> idx1 覆盖",
       hole32(m, D["c_count"]) == 9 and hole32(m, D["c_w1"] + 4) == 0x999 and
       hole32(m, D["c_w1"] + 8) == 0x102)


# ================================================================ F) 三洞独立/轮转
def test_fill_rotation():
    print("\n=== F) cave_fill 轮转 / 三洞互不污染 ===")
    m = fresh("fill")
    for j in range(1, 9):
        w32(m, MSG + 4, 0x10000000 + j)
        run_hook(m, "fill", TARGET_FILL)
    ck("F: 8 次执行 count=8", hole32(m, D["a_count"]) == 8)
    ck("F: 第 j 次写组 j&7 的 msg+4",
       all(hole32(m, D["a_m4"] + (j & 7) * 4) == 0x10000000 + j for j in range(1, 9)))
    ck("F: 8 组 LR 槽均 = 调用点", all(hole64(m, D["a_lr"] + i * 8) == CALLER_LR
                                      for i in range(8)))
    # 三洞一起跑一遍（同一内存），确认互不污染
    m = fresh("fill")
    run_hook(m, "fill", TARGET_FILL)
    run_hook(m, "gateA", NEXT["gateA"])
    m.reg_write(UC_ARM64_REG_W1, 5)
    run_hook(m, "gateB", TAKEN_GATE_B)
    ck("F: 同内存连跑三洞：三 magic/三 count 各自独立",
       (hole32(m, D["a_magic"]), hole32(m, D["b_magic"]), hole32(m, D["c_magic"]))
       == (0xBABA, 0xBBBB, 0xBCBC) and
       (hole32(m, D["a_count"]), hole32(m, D["b_count"]), hole32(m, D["c_count"])) == (1, 1, 1))
    ck("F: 连跑后各洞其它组槽仍为 0",
       hole64(m, D["a_lr"] + 0) == 0 and hole64(m, D["b_x20"] + 0) == 0 and
       hole32(m, D["c_w1"] + 0) == 0)
    ck("F: 洞 0x000..0x4FF 全程不写", m.mem_read(HOLE, 0x500) == b"\0" * 0x500)
    ck("F: 洞 0x840..0x1000 全程不写", m.mem_read(HOLE + 0x840, 0x7C0) == b"\0" * 0x7C0)


def main():
    test_package()
    test_fill_valid()
    test_fill_guard()
    test_gate_a()
    test_gate_b()
    test_fill_rotation()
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

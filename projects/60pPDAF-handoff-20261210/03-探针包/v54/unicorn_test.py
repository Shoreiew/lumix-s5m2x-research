#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v5.4 录制中真相探针包离线验证（Unicorn 2.1.x，不连相机）

覆盖（>=30 断言，实际 ~90）：
  A) 包级：cave 196B/<=0x110/不越 0x1EDC；hook 编码目标=0x1_1CA37DC0；重放字=stock
     a9be53f3；尾 b=0x1_1D301114；5 desc/NEW<=0x400；洞字段表；静态审计（2 adrp / plan
     读在范围检查之后 / 只写洞）。
  B) 有效 plan：全部洞字段正确、PC->NEXT、SP/x0/x1/x2/x19/x20/x30/NZCV 保持、重放后
     SP=SP0-0x20（stock 语义）、源内存/事件不改、栈只多出 replay 压栈、洞 0x260+ 不写。
  C) 无效 plan（0/0xDEADBEEF/低于/高于窗口/窗口边界）：不 deref、不 fault、plan 相对
     字段保持 0、LR/plan/事件仍写、寄存器保持。
  D) 槽轮转：count 递增 / idx=count&7 / 第 9 次覆盖第 1 组 / 预置 count=7 后 idx=0 覆盖。
  E) fault-location：plan 在窗口内但页未映射 ⇒ 唯一 fault 在首个 plan deref，且 magic/
     count/LR/plan 已在 fault 前落盘（"magic 最先"自证）。
  F) NZCV 变体（0/0xA0000000）与 x30=0 保持。

用法：.venv-mac/bin/python work/s9port/probe/v54/unicorn_test.py
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
META = json.loads((HERE / "build_v54.json").read_text())
CAVE = (HERE / "cave_v54.bin").read_bytes()

APP_VA = 0x1_1CA36000
CAVE_VA = int(META["cave"]["va"], 16)               # 0x1_1CA37DC0
CAVE_PAGE = CAVE_VA & ~0xFFF
HOOK_VA = int(META["hook"]["site_va"], 16)          # 0x1_1D301110
HOOK_PAGE = HOOK_VA & ~0xFFF
NEXT_VA = int(META["hook"]["next_va"], 16)          # 0x1_1D301114
HOLE = int(META["hole"]["va"], 16)                  # 0x1_1A000000
EVENT = int(META["event"]["va"], 16)                # 0x1_160B6658
EVENT_PAGE = EVENT & ~0xFFF
STACK = 0x1_7F000000
SP0 = STACK + 0xFE00
REPLAY_OFF = int(META["cave"]["replay_off"])
REPLAY_ADDR = CAVE_VA + REPLAY_OFF
CODE_LEN = int(META["cave"]["len"])
HOOK_WORD = bytes.fromhex(META["hook"]["new_le"])
HOOK_ORIG = bytes.fromhex(META["hook"]["orig_le"])

PLAN = 0x1_16E63700                                  # 视频请求 plan（◆ 静态值）
PLAN_PAGES = sorted({PLAN & ~0xFFF, (PLAN + 0xC98) & ~0xFFF})   # 0x1_16E63000/0x1_16E64000
PLAN2 = 0x1_16F00000
PLAN2_EXTRA = [(PLAN2 & ~0xFFF), ((PLAN2 + 0xCA4) & ~0xFFF)]
NEARTOP_PLAN = 0x1_1FFFF000

P10 = 2
P0 = 0x12345678
C98 = 1
CA4 = 1
EV = 0x00040002                    # A6658：bit1=1（J1 置位）+ bit17 噪声
LR = 0x89C55C                      # 视频路径 capture_seq_monitor 的 BL 返回地址
X0, X2, X19, X20 = 0xAAA0, 0xBBB2, 0x19191919, 0x20202020
NZCV = 0xF0000000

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


def make_uc(pages):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in sorted(set(pages)):
        m.mem_map(base, size)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def set_regs(m, plan=PLAN, lr=LR, x0=X0, x2=X2, nzcv=NZCV, sp=SP0, x30=None):
    vals = [
        (UC_ARM64_REG_X0, x0), (UC_ARM64_REG_X1, plan), (UC_ARM64_REG_X2, x2),
        (UC_ARM64_REG_X9, 0x9999), (UC_ARM64_REG_X10, 0xAAAA),
        (UC_ARM64_REG_X11, 0xBBBB), (UC_ARM64_REG_X12, 0xCCCC),
        (UC_ARM64_REG_X13, 0xDDDD), (UC_ARM64_REG_X15, 0x1515),
        (UC_ARM64_REG_X16, 0x1616), (UC_ARM64_REG_X17, 0x1717),
        (UC_ARM64_REG_X19, X19), (UC_ARM64_REG_X20, X20),
        (UC_ARM64_REG_X25, 0x25252525),
        (UC_ARM64_REG_X30, lr if x30 is None else x30),
        (UC_ARM64_REG_NZCV, nzcv), (UC_ARM64_REG_SP, sp),
    ]
    for r, v in vals:
        m.reg_write(r, v)


def init_plan(m, plan, c98=C98, ca4=CA4, p10=P10, p0=P0):
    w32(m, plan + 0, p0)
    w32(m, plan + 0x10, p10)
    w32(m, plan + 0xC98, c98)
    w32(m, plan + 0xCA4, ca4)


def init_hole(m):
    m.mem_write(HOLE, b"\0" * 0x1000)


def init_event(m, val=EV):
    w32(m, EVENT, val)


DEFAULT_PAGES = [((CAVE_PAGE), 0x1000), (HOOK_PAGE, 0x1000), (HOLE, 0x1000),
                 (STACK, 0x10000), (EVENT_PAGE, 0x1000)] + \
                [(p, 0x1000) for p in PLAN_PAGES]


def fresh(plan=PLAN):
    m = make_uc(DEFAULT_PAGES)
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    if plan is not None:
        init_plan(m, plan)
    set_regs(m, plan=plan if plan is not None else 0)
    return m


def run(m, start=None, until=NEXT_VA):
    m.emu_start(HOOK_VA if start is None else start, until)
    return m.reg_read(UC_ARM64_REG_PC)


def fields(m):
    r4 = lambda off: u32(m, HOLE + off)
    r8 = lambda off: u64(m, HOLE + off)
    return dict(
        magic=r4(0x100), count=r4(0x104),
        lr=[r8(0x140 + i * 8) for i in range(8)],
        plan=[r8(0x180 + i * 8) for i in range(8)],
        c98=[r4(0x1C0 + i * 4) for i in range(8)],
        ca4=[r4(0x1E0 + i * 4) for i in range(8)],
        p10=[r4(0x200 + i * 4) for i in range(8)],
        p0=[r4(0x220 + i * 4) for i in range(8)],
        ev=[r4(0x240 + i * 4) for i in range(8)],
    )


def check_regs(m, tag, plan=PLAN, lr=LR, nzcv=NZCV):
    ck(tag + ": x0/x1/x2 保持",
       [m.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2)]
       == [X0, plan, X2])
    ck(tag + ": x19/x20 保持",
       [m.reg_read(UC_ARM64_REG_X19), m.reg_read(UC_ARM64_REG_X20)] == [X19, X20])
    ck(tag + ": x30 保持", m.reg_read(UC_ARM64_REG_X30) == lr, hex(m.reg_read(UC_ARM64_REG_X30)))
    ck(tag + ": NZCV 保持", m.reg_read(UC_ARM64_REG_NZCV) == nzcv,
       hex(m.reg_read(UC_ARM64_REG_NZCV)))
    ck(tag + ": 重放后 SP = SP0-0x20（stock stp 语义）",
       m.reg_read(UC_ARM64_REG_SP) == SP0 - 0x20, hex(m.reg_read(UC_ARM64_REG_SP)))


def stack_check(m, tag):
    ck(tag + ": 重放压栈 [SP0-0x20]=x19 / [SP0-0x18]=x20",
       u64(m, SP0 - 0x20) == X19 and u64(m, SP0 - 0x18) == X20)
    ck(tag + ": 栈上其余字节不动（SP0-0x40..SP0 除 -0x20/-0x18）",
       m.mem_read(SP0 - 0x40, 0x20) == b"\0" * 0x20 and m.mem_read(SP0, 8) == b"\0" * 8)


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 / 静态审计 ===")
    ck("A: cave 长度 196B == json", len(CAVE) == CODE_LEN == 196, str(len(CAVE)))
    ck("A: cave <= 0x110 且不越 v5.2 cave B 区 0x1EDC",
       len(CAVE) <= 0x110 and 0x1DC0 + len(CAVE) <= 0x1EDC)
    ck("A: cave 4B 对齐", len(CAVE) % 4 == 0)
    ck("A: hook 原字 stock = a9be53f3", META["hook"]["orig_le"] == "f353bea9")
    ck("A: hook 新字 = b 0x1_1CA37DC0",
       struct.unpack("<I", HOOK_WORD)[0] == int(META["hook"]["new_word"], 16))
    hw = struct.unpack("<I", HOOK_WORD)[0]
    imm = hw & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    ck("A: hook 分支目标 = cave 入口", HOOK_VA + (imm << 2) == CAVE_VA,
       hex(HOOK_VA + (imm << 2)))
    ck("A: hook 新字 != 原字", HOOK_WORD != HOOK_ORIG)
    ck("A: cave 重放字 @+0x%X = a9be53f3" % REPLAY_OFF,
       struct.unpack_from("<I", CAVE, REPLAY_OFF)[0] == 0xA9BE53F3)
    last = struct.unpack_from("<I", CAVE, CODE_LEN - 4)[0]
    lim = last & 0x03FFFFFF
    if lim & 0x02000000:
        lim -= 0x04000000
    ck("A: cave 尾 b -> 0x1_1D301114", CAVE_VA + CODE_LEN - 4 + (lim << 2) == NEXT_VA,
       hex(CAVE_VA + CODE_LEN - 4 + (lim << 2)))
    st = META["stage"]
    ck("A: 5 个描述符", len(st["descs"]) == 5 == st["ndesc"])
    ck("A: NEW 总长 748B <= 0x400", st["new_total"] == 748 <= 0x400,
       str(st["new_total"]))
    desc = bytes.fromhex(st["desc_bytes_hex"])
    parsed = [struct.unpack_from("<QII", desc, i * 16) for i in range(5)]
    ck("A: desc0 = SDM10 192B @0x4_1EAF9F60 src_off 0",
       parsed[0] == (0x4_1EAF9F60, 192, 0), str(parsed[0]))
    ck("A: desc1 = E1 4B @0x4_1D2D5834 src_off 192",
       parsed[1] == (0x4_1D2D5834, 4, 192), str(parsed[1]))
    ck("A: desc2 = cave 196B @0x4_1CA37DC0 src_off 196",
       parsed[2] == (0x4_1CA37DC0, 196, 196), str(parsed[2]))
    ck("A: desc3 = hook 4B @0x4_1D301110 src_off 392",
       parsed[3] == (0x4_1D301110, 4, 392), str(parsed[3]))
    ck("A: desc4 = 清洞 @0x4_1A000100 len 0x160 src_off 396",
       parsed[4] == (0x4_1A000100, 0x160, 396), str(parsed[4]))
    ck("A: src_off 连续 0/192/196/392/396 且末段=total",
       [p[2] for p in parsed] == [0, 192, 196, 392, 396] and 396 + 0x160 == 748)
    ck("A: MB_FLAGS=1（代码补丁 ic ialluis）", st["flags"] == 1)
    ck("A: 窗0 = 0x4_10000000..0x4_30000000",
       st["win0"] == ["0x410000000", "0x430000000"], str(st["win0"]))
    ck("A: 窗1 = 洞 0x4_1A000000..+0x1000",
       st["win1"] == ["0x41a000000", "0x41a001000"], str(st["win1"]))
    pg = META["sdm10"]["pas_gate"]
    ck("A: SDM10 +0x8E stock0 -> new1",
       (pg["off"], pg["stock"], pg["new"]) == ("0x8e", 0, 1), str(pg))
    ck("A: 四段 h1v3 校验规则在 stage.gate_rule",
       "map/TG/VdOut/T0" in st["gate_rule"]["four"])
    ck("A: E1 新字 = NOP 1f2003d5", META["e1"]["new_le"] == "1f2003d5")
    ck("A: 洞字段表 59 项（3 + 8lr + 8plan + 5×8 槽）",
       len(META["hole"]["fields"]) == 3 + 8 + 8 + 5 * 8,
       str(len(META["hole"]["fields"])))
    # 构建器的 capstone 静态审计复用
    import build_v54 as BV
    audit = BV.audit_cave(CAVE, CAVE_VA)
    ck("A: 指令级审计 49 条", audit["insn"] == 49)
    ck("A: 只 2 个 adrp：洞/事件页",
       audit["adrp_pages"] == ["0x11a000000", "0x1160b6000"], str(audit["adrp_pages"]))
    ck("A: plan 4 个读偏移 = 0/0x10/0xC98/0xCA4",
       [o for _, o in audit["plan_reads"]] == ["0xc98", "0xca4", "0x10", "0x0"])
    ck("A: plan deref 全在范围检查分支之后",
       all(i > audit["branch_insn"] for i, _ in audit["plan_reads"]))
    ck("A: 7×dc civac + 2×dsb ish", audit["dc_civac"] == 7 and audit["dsb"] == 2)
    ck("A: cave 首条指令 = sub sp（NZCV 帧）",
       struct.unpack_from("<I", CAVE, 0)[0] == 0xD10043FF)
    ck("A: 末尾第 2 条 = 重放 stock；最后 = 尾 b",
       struct.unpack_from("<I", CAVE, CODE_LEN - 8)[0] == 0xA9BE53F3 and
       (struct.unpack_from("<I", CAVE, CODE_LEN - 4)[0] & 0xFC000000) == 0x14000000)


# ================================================================ B) 有效 plan
def test_valid():
    print("\n=== B) 有效 plan：全部字段 / 寄存器保持 / 重放 ===")
    m = fresh()
    pc = run(m)
    f = fields(m)
    idx = 1                      # 先 count++ 再 idx=count&7 ⇒ 首次执行 idx=1
    ck("B: PC -> 0x1_1D301114", pc == NEXT_VA, hex(pc))
    ck("B: magic=0xB8B8", f["magic"] == 0xB8B8, hex(f["magic"]))
    ck("B: count=1", f["count"] == 1, str(f["count"]))
    ck("B: 首次执行 idx=1（先 count++ 再 idx=count&7）", idx == 1)
    ck("B: idx1 LR = x30（视频路径 0x89C55C）", f["lr"][idx] == LR, hex(f["lr"][idx]))
    ck("B: idx1 plan = x1", f["plan"][idx] == PLAN, hex(f["plan"][idx]))
    ck("B: idx1 planC98 = 1", f["c98"][idx] == C98, str(f["c98"][idx]))
    ck("B: idx1 planCA4 = 1", f["ca4"][idx] == CA4, str(f["ca4"][idx]))
    ck("B: idx1 plan+0x10 = %d" % P10, f["p10"][idx] == P10, str(f["p10"][idx]))
    ck("B: idx1 plan+0x0 = %#x" % P0, f["p0"][idx] == P0, hex(f["p0"][idx]))
    ck("B: idx1 事件 A6658 = %#x" % EV, f["ev"][idx] == EV, hex(f["ev"][idx]))
    ck("B: 其余 7 组槽为 0",
       all(i == idx or (f["lr"][i] == 0 and f["plan"][i] == 0 and f["c98"][i] == 0
                        and f["ev"][i] == 0) for i in range(8)))
    check_regs(m, "B")
    stack_check(m, "B")
    ck("B: 源 plan/事件内存未被改写",
       u32(m, PLAN + 0xC98) == C98 and u32(m, PLAN + 0xCA4) == CA4
       and u32(m, EVENT) == EV and u64(m, PLAN + 0) == P0)
    ck("B: 洞 0x260..0x2A0 不写（cave 上界 0x260）",
       m.mem_read(HOLE + 0x260, 0x40) == b"\0" * 0x40)
    ck("B: 洞 0x108..0x13F 保留区不写", m.mem_read(HOLE + 0x108, 0x38) == b"\0" * 0x38)
    # 安全段（到重放前）SP 必须回入口值
    m2 = fresh()
    pc2 = run(m2, until=REPLAY_ADDR)
    ck("B: 安全段跑到重放前 PC=REPLAY_ADDR", pc2 == REPLAY_ADDR, hex(pc2))
    ck("B: 重放前 SP 恢复入口值（无残留帧）", m2.reg_read(UC_ARM64_REG_SP) == SP0,
       hex(m2.reg_read(UC_ARM64_REG_SP)))


# ================================================================ C) 无效 plan
def test_invalid_plan():
    print("\n=== C) 无效 plan：范围检查生效（不 deref、不 fault）===")
    cases = [
        ("plan=0", 0),
        ("plan=0xDEADBEEF", 0xDEADBEEF),
        ("plan=0x1_05000000（低于窗口）", 0x1_05000000),
        ("plan=0x1_25000000（高于窗口）", 0x1_25000000),
        ("plan=0x1_20000000（窗口上界，开区间排除）", 0x1_20000000),
        ("plan=0x1_0FFFFFFF（窗口下界-1）", 0x1_0FFFFFFF),
    ]
    for name, plan in cases:
        m = fresh(plan=None)
        set_regs(m, plan=plan, lr=0xCAFE)
        try:
            pc = run(m)
            fault = None
        except UcError as e:
            pc, fault = None, e
        f = fields(m)
        ck("C[%s]: 不 fault（未 deref）" % name, fault is None, repr(fault))
        ck("C[%s]: PC -> NEXT" % name, pc == NEXT_VA, hex(pc or 0))
        ck("C[%s]: magic/count 已落盘（count=1）" % name,
           f["magic"] == 0xB8B8 and f["count"] == 1)
        ck("C[%s]: LR/plan/事件仍无条件采样（idx1）" % name,
           f["lr"][1] == 0xCAFE and f["plan"][1] == plan and f["ev"][1] == EV)
        ck("C[%s]: plan 相对字段=0（未解引用）" % name,
           f["c98"][1] == 0 and f["ca4"][1] == 0 and f["p10"][1] == 0 and f["p0"][1] == 0)
        check_regs(m, "C[%s]" % name, plan=plan, lr=0xCAFE)
    # 近窗口上界但页映射：字段正确（plan+0xC98 仍在同页）
    m = make_uc(DEFAULT_PAGES + [(NEARTOP_PLAN & ~0xFFF, 0x1000)])
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    init_plan(m, NEARTOP_PLAN, c98=1, ca4=0, p10=2, p0=0x55)
    set_regs(m, plan=NEARTOP_PLAN, lr=LR)
    pc = run(m)
    f = fields(m)
    ck("C[近上界]: plan=0x1_1FFFF000 不 fault", pc == NEXT_VA, hex(pc))
    ck("C[近上界]: 字段正确（同页，idx1）",
       f["c98"][1] == 1 and f["ca4"][1] == 0 and f["p10"][1] == 2 and f["p0"][1] == 0x55)
    ck("C[近上界]: LR=0x89C55C 保持", f["lr"][1] == LR)


def test_rotation():
    print("\n=== D) 槽轮转 idx=count&7 / 覆盖 ===")
    m = fresh()
    for k in range(1, 9):                 # 第 k 次执行：count=k, idx=k&7
        set_regs(m, plan=PLAN, lr=LR + k - 1)
        run(m)
    f = fields(m)
    ck("D: 8 次执行 count=8", f["count"] == 8, str(f["count"]))
    ck("D: 第 k 次写组 k&7（lr[1..7]=LR+0..6, lr[0]=LR+7）",
       [f["lr"][i] for i in range(8)] == [LR + 7, LR + 0, LR + 1, LR + 2,
                                          LR + 3, LR + 4, LR + 5, LR + 6],
       str(f["lr"]))
    # 第 9 次覆盖 idx1
    set_regs(m, plan=PLAN, lr=0xDEAD1234)
    run(m)
    f = fields(m)
    ck("D: 第 9 次 count=9", f["count"] == 9, str(f["count"]))
    ck("D: 第 9 次覆盖组1（lr[1]=0xDEAD1234）", f["lr"][1] == 0xDEAD1234, hex(f["lr"][1]))
    ck("D: 其余槽不变（lr[2]=LR+1）", f["lr"][2] == LR + 1)
    # 预置 count=7 后下一次 count=8 -> idx0
    w32(m, HOLE + 0x104, 7)
    set_regs(m, plan=PLAN, lr=0x5566)
    run(m)
    f = fields(m)
    ck("D: 预置 count=7 -> count=8 -> idx0 覆盖", f["count"] == 8 and f["lr"][0] == 0x5566,
       "count=%d lr0=%#x" % (f["count"], f["lr"][0]))
    ck("D: 8 组 plan 槽均 = PLAN", all(v == PLAN for v in f["plan"]))
    ck("D: 8 组 c98 槽均 = 1", all(v == 1 for v in f["c98"]))


# ================================================================ E) fault-location
def test_fault_location():
    print("\n=== E) fault-location：plan 在窗口内但页未映射 ===")
    plan = 0x1_10000100           # (>>28)==0x11 通过范围检查；页未映射
    m = make_uc(DEFAULT_PAGES)    # 不含 plan 页
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    set_regs(m, plan=plan, lr=0x7777)
    fault = None
    try:
        run(m)
    except UcError as e:
        fault = e
    ck("E: 窗口内未映射 plan ⇒ fault（证明范围检查后确实 deref）", fault is not None)
    pc = m.reg_read(UC_ARM64_REG_PC)
    import build_v54 as BV
    audit = BV.audit_cave(CAVE, CAVE_VA)
    first_read_idx = audit["plan_reads"][0][0]
    ck("E: fault PC = 首个 plan deref（cave+0x%X）" % (first_read_idx * 4),
       pc == CAVE_VA + first_read_idx * 4, hex(pc))
    f = fields(m)
    ck("E: fault 前 magic 已落盘", f["magic"] == 0xB8B8, hex(f["magic"]))
    ck("E: fault 前 count 已落盘", f["count"] == 1, str(f["count"]))
    ck("E: fault 前 LR/plan 槽已写（idx1）",
       f["lr"][1] == 0x7777 and f["plan"][1] == plan)


def test_nzcv():
    print("\n=== F) NZCV 变体 / x30=0 ===")
    for nz in (0x00000000, 0xA0000000, 0x60000000):
        m = fresh()
        set_regs(m, nzcv=nz)
        run(m)
        ck("F: NZCV=%#x 保持" % nz, m.reg_read(UC_ARM64_REG_NZCV) == nz,
           hex(m.reg_read(UC_ARM64_REG_NZCV)))
        ck("F: NZCV=%#x 字段正确" % nz, fields(m)["c98"][1] == 1)
    m = fresh()
    set_regs(m, lr=0)
    run(m)
    ck("F: x30=0 采样正确（lr[1]=0）", fields(m)["lr"][1] == 0)
    ck("F: x30=0 保持", m.reg_read(UC_ARM64_REG_X30) == 0)


def main():
    test_package()
    test_valid()
    test_invalid_plan()
    test_rotation()
    test_fault_location()
    test_nzcv()
    print("\n" + "=" * 60)
    print("PASS %d / FAIL %d（共 %d 断言）" % (len(PASS), len(FAIL), len(PASS) + len(FAIL)))
    if FAIL:
        print("FAIL 列表：")
        for x in FAIL:
            print("  -", x)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

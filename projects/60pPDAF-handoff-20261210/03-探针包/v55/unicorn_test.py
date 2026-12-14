#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v5.5 End 侧 record 描述符探针包离线验证（Unicorn 2.1.x，不连相机）

覆盖（>=25 断言，实际 ~110）：
  A) 包级：cave 220B(=55 insns) <=0x100、不越 0x2000、file 0x1E90；hook 原字
     098d83d2=mov x9,#0x1c68、新字 b 目标=CAVE_VA、重放字=原指令、尾 b=NEXT_VA；
     2 desc/224B/FLAGS=1/窗口；洞字段表；capstone 静态审计。
  B) 有效 record（x24 在范围）：5 个字段 + record 指针 + 事件全部落洞；PC→NEXT_VA；
     x9==0x1C68；x0-x8/x10-x17/x18/x19/x20-x24/x30/SP 保持；record 源内存不写；
     洞其它区域不动；8 组其余槽为 0。
  C) 无效 record（0/0xDEADBEEF/低于/高于/上界）：不 deref、不 fault、字段槽保持 0、
     record 指针槽/事件仍写、寄存器保持。
  D) 边界：x24=0x1_0F000000（含）与 0x1_3FFFFFFF（含）⇒ 正常 deref；
     范围检查区间语义 = [0x1_0F000000, 0x1_40000000)。
  E) fault-location：x24 在窗口内但页未映射 ⇒ 唯一 fault 在首个 record deref，
     magic/count/record 槽已在 fault 前落盘（"magic 最先"自证）。
  F) 槽轮转：count 递增 / idx=count&7 / 第 9 次覆盖组1 / 预置 count=7 → idx0。

用法：.venv-mac/bin/python work/s9port/probe/v55/unicorn_test.py
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
META = json.loads((HERE / "build_v55.json").read_text())
CAVE = (HERE / "cave_v55.bin").read_bytes()

CAVE_VA = int(META["cave"]["va"], 16)               # 0x1_1CA37E90
CAVE_PAGE = CAVE_VA & ~0xFFF
HOOK_VA = int(META["hook"]["site_va"], 16)          # 0x1_1D776758
HOOK_PAGE = HOOK_VA & ~0xFFF
NEXT_VA = int(META["hook"]["next_va"], 16)          # 0x1_1D77675C
HOLE = int(META["hole"]["va"], 16)                  # 0x1_1A000000
EVENT = int(META["event"]["va"], 16)                # 0x1_160B6658
EVENT_PAGE = EVENT & ~0xFFF
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
CODE_LEN = int(META["cave"]["len"])
REPLAY_OFF = int(META["cave"]["replay_off"])
HOOK_WORD = bytes.fromhex(META["hook"]["new_le"])
HOOK_ORIG = bytes.fromhex(META["hook"]["orig_le"])

# ---- record：x24 采样指针（有效；3 页覆盖 +0x22B0）----
REC = 0x1_16E63000
REC_PAGES = [REC & ~0xFFF, (REC + 0x1000) & ~0xFFF, (REC + 0x2000) & ~0xFFF]
V1C68 = 0x11223344
V1C6C = 0x55667788
VC98 = 0x00000001
VCA4 = 0x00000002
V22B0 = 0xAABBCCDD
EV = 0x00040002                       # A6658：bit1=1（J1 置位）+ 噪声位

# 需保持的寄存器（x9 例外：必须=0x1C68；x24=record 指针）
KEEP_X = list(range(0, 9)) + list(range(10, 18)) + [18, 19] + list(range(20, 25)) + [25, 30]
REGVAL = {}
for _r in range(31):
    REGVAL[_r] = 0x1000 + _r                 # 各不相同的哨兵
REGVAL[9] = 0x99999999                       # x9 入口值（必须被改成 0x1C68）
REGVAL[24] = REC                             # x24 = record（不能被破坏）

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
        base &= ~0xFFF
        m.mem_map(base, (size + 0xFFF) & ~0xFFF)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def set_regs(m, rec=REC):
    for r, v in REGVAL.items():
        m.reg_write(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % r), v)
    m.reg_write(UC_ARM64_REG_X24, rec)
    m.reg_write(UC_ARM64_REG_SP, SP0)


DEFAULT_PAGES = [(CAVE_PAGE, 0x1000), (HOOK_PAGE, 0x1000), (HOLE, 0x1000),
                 (STACK, 0x10000), (EVENT_PAGE, 0x1000)] + [(p, 0x1000) for p in REC_PAGES]


def init_hole(m, pre=b""):
    m.mem_write(HOLE, b"\0" * 0x1000)
    if pre:
        m.mem_write(HOLE + 0x300, pre)


def init_record(m, rec=REC, v1c68=V1C68, v1c6c=V1C6C, vc98=VC98, vca4=VCA4, v22b0=V22B0):
    w32(m, rec + 0x1C68, v1c68)
    w32(m, rec + 0x1C6C, v1c6c)
    w32(m, rec + 0xC98, vc98)
    w32(m, rec + 0xCA4, vca4)
    w32(m, rec + 0x22B0, v22b0)


def init_event(m, val=EV):
    w32(m, EVENT, val)


def fresh(rec=REC, rec_values=None, init_mem=True):
    m = make_uc(DEFAULT_PAGES)
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    if init_mem:
        init_record(m, rec, **(rec_values or {}))
    set_regs(m, rec)
    return m


def run(m, start=HOOK_VA, until=NEXT_VA):
    m.emu_start(start, until)
    return m.reg_read(UC_ARM64_REG_PC)


def x(m, r):
    return m.reg_read(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % r))


def fields(m):
    r4 = lambda off: u32(m, HOLE + off)
    r8 = lambda off: u64(m, HOLE + off)
    return dict(
        magic=r4(0x300), count=r4(0x304),
        rec=[r8(0x340 + i * 8) for i in range(8)],
        v1c68=[r4(0x380 + i * 4) for i in range(8)],
        v1c6c=[r4(0x3A0 + i * 4) for i in range(8)],
        vc98=[r4(0x3C0 + i * 4) for i in range(8)],
        vca4=[r4(0x3E0 + i * 4) for i in range(8)],
        v22b0=[r4(0x400 + i * 4) for i in range(8)],
        ev=[r4(0x420 + i * 4) for i in range(8)],
    )


def check_keep(m, tag, rec=REC):
    bad = []
    for r in KEEP_X:
        want = REGVAL[r]
        got = x(m, r)
        if got != want:
            bad.append((r, hex(want), hex(got)))
    ck(tag + ": x0-x8/x10-x17/x18/x19/x20-x24/x25/x30 全部保持", not bad, str(bad[:4]))
    ck(tag + ": x9 = 0x1C68（原指令语义）", x(m, 9) == 0x1C68, hex(x(m, 9)))
    ck(tag + ": SP 恢复入口值（0x40 帧完全回卷）", m.reg_read(UC_ARM64_REG_SP) == SP0,
       hex(m.reg_read(UC_ARM64_REG_SP)))
    ck(tag + ": x24 = record 指针保持", x(m, 24) == rec, hex(x(m, 24)))


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 / 静态审计 ===")
    ck("A: cave 长度 220B == json == 55 insns", len(CAVE) == CODE_LEN == 220 and CODE_LEN // 4 == 55,
       "%dB" % len(CAVE))
    ck("A: cave <= 0x100 且不越 0x2000", len(CAVE) <= 0x100 and 0x1E90 + len(CAVE) <= 0x2000)
    ck("A: cave 4B 对齐", len(CAVE) % 4 == 0)
    ck("A: hook 原字 = 098d83d2（mov x9,#0x1c68）",
       META["hook"]["orig_le"] == "098d83d2" and
       struct.unpack("<I", HOOK_ORIG)[0] == 0xD2838D09)
    hw = struct.unpack("<I", HOOK_WORD)[0]
    imm = hw & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    ck("A: hook 新字 = b 到 CAVE_VA", HOOK_VA + (imm << 2) == CAVE_VA,
       "%#x -> %#x" % (HOOK_VA, HOOK_VA + (imm << 2)))
    ck("A: hook 新字 != 原字", HOOK_WORD != HOOK_ORIG)
    ck("A: cave 重放字 @+0x%X = 原指令 098d83d2" % REPLAY_OFF,
       struct.unpack_from("<I", CAVE, REPLAY_OFF)[0] == 0xD2838D09)
    last = struct.unpack_from("<I", CAVE, CODE_LEN - 4)[0]
    lim = last & 0x03FFFFFF
    if lim & 0x02000000:
        lim -= 0x04000000
    ck("A: cave 尾 b -> NEXT_VA（0xD4075C）", CAVE_VA + CODE_LEN - 4 + (lim << 2) == NEXT_VA,
       hex(CAVE_VA + CODE_LEN - 4 + (lim << 2)))
    st = META["stage"]
    ck("A: 2 个描述符", st["ndesc"] == 2 == len(st["descs"]))
    ck("A: NEW 总长 224B <= 0x400", st["new_total"] == 224 <= 0x400, str(st["new_total"]))
    desc = bytes.fromhex(st["desc_bytes_hex"])
    parsed = [struct.unpack_from("<QII", desc, i * 16) for i in range(2)]
    ck("A: desc0 = cave2 220B @0x4_1CA37E90 src_off 0",
       parsed[0] == (0x4_1CA37E90, 220, 0), str(parsed[0]))
    ck("A: desc1 = hook2 4B @0x4_1D776758 src_off 220",
       parsed[1] == (0x4_1D776758, 4, 220), str(parsed[1]))
    ck("A: MB_FLAGS=1", st["flags"] == 1)
    ck("A: 窗0 = 0x4_10000000..0x4_30000000",
       st["win0"] == ["0x410000000", "0x430000000"], str(st["win0"]))
    ck("A: 窗1 = 洞 0x4_1A000000..+0x1000",
       st["win1"] == ["0x41a000000", "0x41a001000"], str(st["win1"]))
    ck("A: 洞字段表 58 项（2 + 8*(1+5+1)）", len(META["hole"]["fields"]) == 58,
       str(len(META["hole"]["fields"])))
    ck("A: next_va = 0x1_1D77675C（按 file 计算，非行文笔误）",
       int(META["hook"]["next_va"], 16) == 0x1_1D77675C, META["hook"]["next_va"])
    ck("A: record 关键证据语义在 json",
       "param+0x90" in META["record"]["key_evidence"])
    # capstone 静态审计（复用 build 的审计函数）
    import build_v55 as BV
    audit = BV.audit_cave(CAVE, CAVE_VA)
    ck("A: 指令级审计 55 条", audit["insn"] == 55)
    ck("A: 只 2 个 adrp：洞页/事件页",
       audit["adrp_pages"] == ["0x11a000000", "0x1160b6000"], str(audit["adrp_pages"]))
    ck("A: record 读偏移 = 0x1C68/0x1C6C/0xC98/0xCA4/0x22B0",
       [o for _, o in audit["record_reads"]] == ["0x1c68", "0x1c6c", "0xc98", "0xca4", "0x22b0"])
    ck("A: record deref 全在范围检查分支之后",
       all(i > audit["cond_branches"][3][0] for i, _ in audit["record_reads"]))
    ck("A: 早 flush(0x300) + flush 循环各 1 条 dc civac，共 2 dsb",
       audit["dc_civac"] == 2 and audit["dsb"] == 2)
    ck("A: 首条 = stp x10,x11,[sp,#-0x40]!",
       struct.unpack_from("<I", CAVE, 0)[0] == 0xA9BC2FEA)


# ================================================================ B) 有效 record
def test_valid():
    print("\n=== B) 有效 record：字段落洞 / 寄存器保持 / PC ===")
    m = fresh()
    pc = run(m)
    f = fields(m)
    idx = 1                       # 先 count++ 再 idx=count&7 ⇒ 首次写组 1
    ck("B: PC -> NEXT_VA 0x1_1D77675C", pc == NEXT_VA, hex(pc))
    ck("B: magic=0xB9B9", f["magic"] == 0xB9B9, hex(f["magic"]))
    ck("B: count=1", f["count"] == 1, str(f["count"]))
    ck("B: record[1] = x24", f["rec"][idx] == REC, hex(f["rec"][idx]))
    ck("B: rec1C68[1] = u32[record+0x1C68]", f["v1c68"][idx] == V1C68, hex(f["v1c68"][idx]))
    ck("B: rec1C6C[1] = u32[record+0x1C6C]（描述符门）", f["v1c6c"][idx] == V1C6C,
       hex(f["v1c6c"][idx]))
    ck("B: recC98[1] = u32[record+0xC98]（pas[0]）", f["vc98"][idx] == VC98, hex(f["vc98"][idx]))
    ck("B: recCA4[1] = u32[record+0xCA4]（pas[1]）", f["vca4"][idx] == VCA4, hex(f["vca4"][idx]))
    ck("B: rec22B0[1] = u32[record+0x22B0]", f["v22b0"][idx] == V22B0, hex(f["v22b0"][idx]))
    ck("B: eventA6658[1] = 0x%X" % EV, f["ev"][idx] == EV, hex(f["ev"][idx]))
    ck("B: 其余 7 组槽全 0",
       all(i == idx or (f["rec"][i] == 0 and f["v1c68"][i] == 0 and f["v1c6c"][i] == 0
                        and f["vc98"][i] == 0 and f["vca4"][i] == 0 and f["v22b0"][i] == 0
                        and f["ev"][i] == 0) for i in range(8)))
    check_keep(m, "B")
    ck("B: record 源内存未被改写",
       u32(m, REC + 0x1C68) == V1C68 and u32(m, REC + 0x1C6C) == V1C6C
       and u32(m, REC + 0xC98) == VC98 and u32(m, REC + 0x22B0) == V22B0)
    ck("B: 洞 0x000..0x2FF 不写", m.mem_read(HOLE, 0x300) == b"\0" * 0x300)
    ck("B: 洞 0x440..0x500 不写（flush 上界外）", m.mem_read(HOLE + 0x440, 0xC0) == b"\0" * 0xC0)
    ck("B: cave 页代码后无溢出写", m.mem_read(CAVE_VA + CODE_LEN, 0x40) == b"\0" * 0x40)
    saved = struct.pack("<QQ", REGVAL[10], REGVAL[11]) + \
        struct.pack("<QQ", REGVAL[12], REGVAL[13]) + \
        struct.pack("<QQ", REGVAL[14], REGVAL[15]) + \
        struct.pack("<QQ", REGVAL[16], REGVAL[17])
    ck("B: SP 帧保存槽内容 = 入口 x10..x17（帧 0x40 全用到，无越界）",
       m.mem_read(SP0 - 0x40, 0x40) == saved)


# ================================================================ C) 无效 record
def test_invalid_rec():
    print("\n=== C) 无效 record：不 deref、不 fault、字段槽=0 ===")
    cases = [
        ("record=0", 0),
        ("record=0xDEADBEEF", 0xDEADBEEF),
        ("record=0x1_05000000（低于窗口）", 0x1_05000000),
        ("record=0x1_0EFFFFFF（下界-1）", 0x1_0EFFFFFF),
        ("record=0x1_40000000（上界，开区间排除）", 0x1_40000000),
        ("record=0x1_50000000（高于窗口）", 0x1_50000000),
    ]
    for name, rec in cases:
        m = fresh(rec=rec, init_mem=False)
        try:
            pc, fault = run(m), None
        except UcError as e:
            pc, fault = None, e
        f = fields(m)
        ck("C[%s]: 不 fault（未 deref）" % name, fault is None, repr(fault))
        ck("C[%s]: PC -> NEXT" % name, pc == NEXT_VA, hex(pc or 0))
        ck("C[%s]: magic/count 已落盘" % name, f["magic"] == 0xB9B9 and f["count"] == 1)
        ck("C[%s]: record[1] 记录无效指针" % name, f["rec"][1] == rec, hex(f["rec"][1]))
        ck("C[%s]: 5 个字段槽=0（未解引用）" % name,
           (f["v1c68"][1], f["v1c6c"][1], f["vc98"][1], f["vca4"][1], f["v22b0"][1])
           == (0, 0, 0, 0, 0))
        ck("C[%s]: 事件仍无条件采样" % name, f["ev"][1] == EV, hex(f["ev"][1]))
        ck("C[%s]: x9=0x1C68 / x24 保持 / SP 回卷" % name,
           x(m, 9) == 0x1C68 and x(m, 24) == rec and
           m.reg_read(UC_ARM64_REG_SP) == SP0)


# ================================================================ D) 边界
def test_boundary():
    print("\n=== D) 范围边界：下界含 / 上界排除 ===")
    # 下界 0x1_0F000000 含：x24>>24 == 0x10F，映射 3 页（+0x22B0 跨页）
    rec = 0x1_0F000000
    pages = DEFAULT_PAGES + [(p, 0x1000) for p in
                             (rec & ~0xFFF, (rec + 0x1000) & ~0xFFF, (rec + 0x2000) & ~0xFFF)]
    m = make_uc(pages)
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    init_record(m, rec)
    set_regs(m, rec)
    pc = run(m)
    f = fields(m)
    ck("D: x24=0x1_0F000000（下界含）不 fault", pc == NEXT_VA, hex(pc))
    ck("D: 下界 5 字段正确",
       (f["v1c68"][1], f["v1c6c"][1], f["vc98"][1], f["vca4"][1], f["v22b0"][1])
       == (V1C68, V1C6C, VC98, VCA4, V22B0))
    ck("D: 下界 record 槽 = 0x1_0F000000", f["rec"][1] == rec)
    # 上界 0x1_3FFFFFFF 含：+0x22B0 落到 0x1_400022AF，需要 0x1_4000_0000..0x1_4000_3000
    rec = 0x1_3FFFFFFF
    pages = DEFAULT_PAGES + [((rec & ~0xFFF), 0x1000)] + [(0x1_40000000, 0x3000)]
    m = make_uc(pages)
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    init_record(m, rec)
    set_regs(m, rec)
    pc = run(m)
    f = fields(m)
    ck("D: x24=0x1_3FFFFFFF（上界内含）不 fault", pc == NEXT_VA, hex(pc))
    ck("D: 上界内 5 字段正确",
       (f["v1c68"][1], f["v1c6c"][1], f["vc98"][1], f["vca4"][1], f["v22b0"][1])
       == (V1C68, V1C6C, VC98, VCA4, V22B0))


# ================================================================ E) fault-location
def test_fault_location():
    print("\n=== E) fault-location：范围通过但页未映射 ===")
    rec = 0x1_10000100             # 范围检查通过；页未映射
    m = make_uc(DEFAULT_PAGES)     # 不含 rec 页
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOOK_VA, HOOK_WORD)
    init_hole(m)
    init_event(m)
    set_regs(m, rec)
    fault = None
    try:
        run(m)
    except UcError as e:
        fault = e
    ck("E: 窗口内未映射 ⇒ fault（证明范围检查后确实 deref）", fault is not None)
    pc = m.reg_read(UC_ARM64_REG_PC)
    import build_v55 as BV
    audit = BV.audit_cave(CAVE, CAVE_VA)
    first_read_idx = audit["record_reads"][0][0]
    ck("E: fault PC = 首个 record deref（cave+0x%X）" % (first_read_idx * 4),
       pc == CAVE_VA + first_read_idx * 4, hex(pc))
    f = fields(m)
    ck("E: fault 前 magic 已落盘", f["magic"] == 0xB9B9, hex(f["magic"]))
    ck("E: fault 前 count 已落盘", f["count"] == 1, str(f["count"]))
    ck("E: fault 前 record 槽已写（idx1）", f["rec"][1] == rec, hex(f["rec"][1]))


# ================================================================ F) 槽轮转
def test_rotation():
    print("\n=== F) count 递增 / idx=count&7 / 覆盖 ===")
    m = fresh()
    for j in range(1, 9):          # 第 j 次：count=j，idx=j&7
        init_record(m, REC, v1c68=0x1000 + j, v1c6c=0x2000 + j)
        run(m)
    f = fields(m)
    ck("F: 8 次执行 count=8", f["count"] == 8, str(f["count"]))
    ok = all(f["v1c68"][j & 7] == 0x1000 + j and f["v1c6c"][j & 7] == 0x2000 + j
             for j in range(1, 9))
    ck("F: 第 j 次写组 j&7（组0=第8次，组1=第1次）", ok,
       str(f["v1c68"]))
    ck("F: 8 组 record 槽均 = REC", all(v == REC for v in f["rec"]))
    init_record(m, REC, v1c68=0x1009, v1c6c=0x2009)
    run(m)
    f = fields(m)
    ck("F: 第 9 次 count=9 -> idx1 覆盖", f["count"] == 9 and f["v1c68"][1] == 0x1009,
       "count=%d v1c68[1]=%#x" % (f["count"], f["v1c68"][1]))
    ck("F: 覆盖后组2 保持第2次值", f["v1c68"][2] == 0x1002, hex(f["v1c68"][2]))
    # 预置 count=7 -> 下一次 count=8 -> idx0
    m = fresh()
    w32(m, HOLE + 0x304, 7)     # 预置 count=7（fresh 已清洞；此处只改 count）
    run(m)
    f = fields(m)
    ck("F: 预置 count=7 -> count=8 -> idx0", f["count"] == 8 and f["rec"][0] == REC,
       "count=%d rec0=%#x" % (f["count"], f["rec"][0]))
    ck("F: 预置测试 v1c68[0] 正确", f["v1c68"][0] == V1C68, hex(f["v1c68"][0]))


def main():
    test_package()
    test_valid()
    test_invalid_rec()
    test_boundary()
    test_fault_location()
    test_rotation()
    print("\n" + "=" * 60)
    print("PASS %d / FAIL %d（共 %d 断言）" % (len(PASS), len(FAIL), len(PASS) + len(FAIL)))
    if FAIL:
        print("FAIL 列表：")
        for n in FAIL:
            print("  -", n)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

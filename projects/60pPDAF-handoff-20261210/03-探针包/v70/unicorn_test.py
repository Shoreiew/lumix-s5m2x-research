#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v7.0「stock 30p 正对照 + h1v3 60p」只读对照探针离线验证（Unicorn）

不连相机。覆盖（>= 40 断言；实测 60+）：
  A) 包级：4 desc / NEW<=0x400 / FLAGS=1 / 两窗口 / desc 顺序+src_off / PA=VA+3G /
     cave stock 零区 file 0x1C00（镜像断言）/ hook 原字镜像 / hook b 目标 / 尾重放+尾 b /
     adrp 页（H1 洞页+事件页；H2/H3 洞页）/ 无栈帧 / 写面基址 / dc+dsb / json 一致性。
  B) H1（StatPas 入口）：PC→原 next / SP−=0x600 / x0/x1/x30 保持 / magic+count+idx /
     槽 1 六个字段（x0/LR/ctx+8/ctx+0xAEAC/ctx+0x318/事件 A6658）/
     连跑 9 次 8 槽轮转 / 坏 ctx 指针不 fault 且不 deref（范围检查生效）/ 不写 H2/H3 区。
  C) H2（fill thunk）：PC→fill 实现 0xD4BB90 / x0/x1/x30 保持 / magic+count+idx /
     LR ring 槽 1 / LR 直方图 bin（视频 vs 静照两类）/ 连跑 9 次 ring+hist / 只写 H2 区。
  D) H3（G2 入口）：PC→原 next / x2=0 重放 / x0/x1/x30 保持 / magic+count+idx /
     槽 1 LR/x0/x1/ctx 标志 / 连跑 9 次 / 坏 x1 不 fault 且不取标志 / 只写 H3 区。
  E) 集成：同内存顺序跑三 cave 互不覆盖；全洞只有 0x2000..0x2310 被写，其余全零。

用法：.venv-mac/bin/python work/s9port/probe/v70/unicorn_test.py
"""
import hashlib
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
import unicorn.arm64_const as a64
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v70.json").read_text())
CAVE = (HERE / "cave_merged.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"

PASS, FAIL = [], []


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))
    return cond


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def xr(m, r):
    return m.reg_read(getattr(a64, "UC_ARM64_REG_X%d" % r))


def wx(m, r, v):
    m.reg_write(getattr(a64, "UC_ARM64_REG_X%d" % r), v & 0xFFFFFFFFFFFFFFFF)


def dec_b(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


# ---------------- 包常量（与 build_v70.json 对齐） ----------------
APP_VA = hx(META["app"]["va"])
APP_PA = hx(META["app"]["pa"])
HOLE = hx(META["hole"]["va"])
SPLIT = META["caves"]["merged"]["split"]
C1 = hx(SPLIT["cave1"]["va"])
C2 = hx(SPLIT["cave2"]["va"])
C3 = hx(SPLIT["cave3"]["va"])
C1_OFF, C2_OFF, C3_OFF = SPLIT["cave1"]["off"], SPLIT["cave2"]["off"], SPLIT["cave3"]["off"]
C1L, C2L, C3L = SPLIT["cave1"]["len"], SPLIT["cave2"]["len"], SPLIT["cave3"]["len"]
CAVE_CODE1 = CAVE[C1_OFF:C1_OFF + C1L]
CAVE_CODE2 = CAVE[C2_OFF:C2_OFF + C2L]
CAVE_CODE3 = CAVE[C3_OFF:C3_OFF + C3L]
H1 = hx(META["hooks"]["statpas"]["site_va"])
H2 = hx(META["hooks"]["fill_thunk"]["site_va"])
H3 = hx(META["hooks"]["g2_entry"]["site_va"])
NEXT1 = hx(META["hooks"]["statpas"]["next_va"])
TARGET2 = hx(META["hooks"]["fill_thunk"]["next_va"])
NEXT3 = hx(META["hooks"]["g2_entry"]["next_va"])
STOCK1 = bytes.fromhex(META["hooks"]["statpas"]["orig_le"])
STOCK2 = bytes.fromhex(META["hooks"]["fill_thunk"]["orig_le"])
STOCK3 = bytes.fromhex(META["hooks"]["g2_entry"]["orig_le"])
NEW1 = bytes.fromhex(META["hooks"]["statpas"]["new_le"])
NEW2 = bytes.fromhex(META["hooks"]["fill_thunk"]["new_le"])
NEW3 = bytes.fromhex(META["hooks"]["g2_entry"]["new_le"])
EVENT_VA = hx(META["addresses"]["event"]["va"])
EVENT_PA = hx(META["addresses"]["event"]["pa"])

H1D = dict(magic=0x2000, count=0x2004, idx=0x2008, slot0=0x2010, slot_size=0x20)
H2D = dict(magic=0x2120, count=0x2124, idx=0x2128, ring=0x2130, hist=0x2170)
H3D = dict(magic=0x2200, count=0x2204, idx=0x2208, slot0=0x2210, slot_size=0x20)
MAGIC1, MAGIC2, MAGIC3 = 0xE1E1, 0xE2E2, 0xE3E3
IDX_MASK = 7
HOLE_MAP_SIZE = 0x4000
CTX_BASE = 0x1_17CDA000
CTX_SIZE = 0x20000
CTX = 0x1_17CDA6F8                      # = CTX_BASE + 0x6F8（在映射区内）
EVENT_PAGE = EVENT_VA & ~0xFFF
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
LR_H1 = APP_VA + 0xDD0110
LR_H2_VIDEO = APP_VA + 0x89E930
LR_H2_STILL = APP_VA + 0x8B4984
LR_H3_VIDEO = APP_VA + 0x89C43C
LR_H3_OTHER = APP_VA + 0x8ABECC
DESC_DUMMY = 0x1_16EA62D8
SENT = {r: 0x11110000 + r * 0x100 for r in range(31)}


def make_uc():
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    m.mem_map(HOLE & ~0xFFF, HOLE_MAP_SIZE)
    m.mem_map(C1 & ~0xFFF, 0x2000)               # 3 段 cave 同页（0x1C00..0x1D8C）
    for page in (NEXT1, TARGET2, NEXT3):
        m.mem_map(page & ~0xFFF, 0x1000)
    m.mem_map(EVENT_PAGE, 0x1000)
    m.mem_map(CTX_BASE, CTX_SIZE)
    m.mem_map(STACK, 0x10000)
    m.mem_write(C1, CAVE_CODE1)
    m.mem_write(C2, CAVE_CODE2)
    m.mem_write(C3, CAVE_CODE3)
    m.mem_write(EVENT_VA, struct.pack("<I", 0x00000002))          # 事件 A6658：bit1=1
    m.mem_write(CTX + 8, struct.pack("<I", 0x11223344))           # PD 帧号
    m.mem_write(CTX + 0xAEAC, struct.pack("<I", 0x55667788))      # PD 主数据哨兵
    m.mem_write(CTX + 0x318, struct.pack("<I", 0x99AABBCC))
    m.mem_write(CTX + 0x3C, bytes([1, 2, 3, 4]))                  # ctx pas 标志 4B
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_regs(m, **kw):
    for r in range(31):
        wx(m, r, SENT[r])
    wx(m, 30, LR_H1)
    for k, v in kw.items():
        wx(m, int(k[1:]), v)


def run(m, begin, until):
    return m.emu_start(begin, until, timeout=500000)


def slot_h1(m, idx):
    return HOLE + H1D["slot0"] + H1D["slot_size"] * idx


def slot_h3(m, idx):
    return HOLE + H3D["slot0"] + H3D["slot_size"] * idx


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    st = META["stage"]
    img = APP.read_bytes()
    descs = st["descs"]
    ck("A1 desc 数 = 4（cave 合并为 1 + 3 hook；<=8 引擎上限）",
       st["ndesc"] == 4 == len(descs), str(st["ndesc"]))
    ck("A2 NEW = %dB <= 0x400 且 == len(cave)+12" % st["new_total"],
       st["new_total"] == len(CAVE) + 12 and st["new_total"] <= 0x400, str(st["new_total"]))
    ck("A3 MB_FLAGS = 1（代码补丁 → IC IALLUIS）", st["flags"] == 1)
    ck("A4 窗0 = 0x4_10000000..0x4_30000000",
       st["win0"] == [hex(0x4_10000000), hex(0x4_30000000)], str(st["win0"]))
    ck("A5 窗1(洞) = 0x4_1A000000..0x4_1A004000",
       st["win1"] == [hex(0x4_1A000000), hex(0x4_1A004000)], str(st["win1"]))
    ck("A6 desc 顺序 = cave_merged / hook_statpas / hook_fill_thunk / hook_g2_entry",
       [d["kind"] for d in descs] == ["cave_merged", "hook_statpas",
                                      "hook_fill_thunk", "hook_g2_entry"],
       str([d["kind"] for d in descs]))
    ck("A7 desc src_off = 0 / %d / %d / %d，len = %d/4/4/4"
       % (len(CAVE), len(CAVE) + 4, len(CAVE) + 8, len(CAVE)),
       [d["src_off"] for d in descs] == [0, len(CAVE), len(CAVE) + 4, len(CAVE) + 8]
       and [d["len"] for d in descs] == [len(CAVE), 4, 4, 4])
    ck("A8 所有 dst PA 在窗0 内且 PA = VA + 0x3_00000000",
       all(0x4_10000000 <= d["pa"] < 0x4_30000000 for d in descs)
       and all(d["pa"] - d["va"] == 0x3_00000000 for d in descs))
    ck("A9 cave file = 0x1C00，镜像 0x1C00..0x1DC0 stock 全零（避开 v6.3 0x1B80 / v5.2 0x1EDC）",
       descs[0]["file"] == 0x1C00 and not any(img[0x1C00:0x1DC0])
       and len(img[0x1C00:0x1DC0]) == 0x1C0)
    ck("A10 cave 总长 %dB <= 0x1C0；三段 16B 对齐、不重叠" % len(CAVE),
       len(CAVE) <= 0x1C0 and C2 % 16 == 0 and C3 % 16 == 0
       and C2 >= C1 + C1L and C3 >= C2 + C2L
       and C2_OFF >= C1_OFF + C1L and C3_OFF >= C2_OFF + C2L)
    ck("A11 cave bin sha256 == json", hashlib.sha256(CAVE).hexdigest()
       == META["caves"]["merged"]["sha256"])
    ck("A12 三 hook 原字 == 镜像（sub sp / b 0xD4BB90 / mov x2,#0）",
       struct.unpack_from("<I", img, 0xCEEE80)[0] == 0xD11803FF
       and struct.unpack_from("<I", img, 0x8CB1B0)[0] == 0x14120278
       and struct.unpack_from("<I", img, 0x89B050)[0] == 0xD2800002)
    ck("A13 三 hook 新 b 目标 = cave1/cave2/cave3 VA",
       dec_b(H1, int.from_bytes(NEW1, "little")) == C1
       and dec_b(H2, int.from_bytes(NEW2, "little")) == C2
       and dec_b(H3, int.from_bytes(NEW3, "little")) == C3)
    ck("A14 三 hook 原 next 字 == 镜像（H1 stp / H2 fill 实现首字 / H3 add x3,x1,x2）",
       struct.unpack_from("<I", img, 0xCEEE84)[0] == 0xA90353F3
       and struct.unpack_from("<I", img, 0xD4BB90)[0] == 0xA9BB53F3
       and struct.unpack_from("<I", img, 0x89B054)[0] == 0x8B020023)
    ck("A15 cave1 尾 = 重放 sub sp,sp,#0x600 + b 原 next",
       struct.unpack_from("<I", CAVE_CODE1, C1L - 8)[0] == 0xD11803FF
       and dec_b(C1 + C1L - 4, struct.unpack_from("<I", CAVE_CODE1, C1L - 4)[0]) == NEXT1)
    ck("A16 cave2 尾 = b 原分支目标 0xD4BB90（无指令重放）",
       dec_b(C2 + C2L - 4, struct.unpack_from("<I", CAVE_CODE2, C2L - 4)[0]) == TARGET2)
    ck("A17 cave3 尾 = 重放 mov x2,#0 + b 原 next",
       struct.unpack_from("<I", CAVE_CODE3, C3L - 8)[0] == 0xD2800002
       and dec_b(C3 + C3L - 4, struct.unpack_from("<I", CAVE_CODE3, C3L - 4)[0]) == NEXT3)
    au = META["audit"]
    ck("A18 adrp：cave1 = 洞页+事件页（x16/x17）；cave2/cave3 = 洞页（x16）",
       au["cave1"]["adrp_pages"] == [hex(HOLE), hex(EVENT_VA & ~0xFFF)]
       and au["cave1"]["adrp_rd"] == [16, 17]
       and au["cave2"]["adrp_pages"] == [hex(HOLE)] and au["cave2"]["adrp_rd"] == [16]
       and au["cave3"]["adrp_pages"] == [hex(HOLE)] and au["cave3"]["adrp_rd"] == [16])
    ck("A19 三 cave 均无栈帧访问（mem_bases 不含 sp）",
       all("sp" not in au[k]["mem_bases"] for k in ("cave1", "cave2", "cave3")))
    ck("A20 三 cave 均 dc civac>=3 且 dsb ish>=1",
       au["cave1"]["dc_civac"] >= 5 and au["cave2"]["dc_civac"] >= 3
       and au["cave3"]["dc_civac"] >= 5
       and all(au[k]["dsb"] >= 1 for k in ("cave1", "cave2", "cave3")))
    ck("A21 写面基址 ⊆ {x16,x13}（构建期审计 store_bases）",
       all(set(au[k]["store_bases"]) <= {"x13", "x16"} for k in ("cave1", "cave2", "cave3")))
    ck("A22 json 洞 read_range=[0x2000,0x2320] / write_span=[0x2000,0x2310]",
       META["hole"]["read_range"] == [0x2000, 0x2320]
       and META["hole"]["write_span"] == [0x2000, 0x2310])
    ck("A23 json 洞布局 21 项（H1 9 + H2 5 + H3 7）", len(META["hole"]["layout"]) == 21,
       str(len(META["hole"]["layout"])))
    ck("A24 事件 A6658：VA 0x1_160B6658 / PA = VA + 0x3_00000000 / H1 直采（不 hook）",
       EVENT_VA == 0x1_160B6658 and EVENT_PA == 0x4_160B6658
       and "u32[VA" in META["hooks"]["statpas"]["sample"])
    ck("A25 H1 LR 期望 = {0xDD0110, 0xDDF8F4}（call-site +4）；H2/H3 LR 期望已记录",
       META["addresses"]["statpas"]["lr_expected_file"] == ["0xdd0110", "0xddf8f4"]
       and META["addresses"]["fill_thunk"]["lr_video_file"] == "0x89e930"
       and META["addresses"]["fill_thunk"]["lr_still_file"] == "0x8b4984"
       and META["addresses"]["g2_entry"]["lr_video_file"] == "0x89c43c"
       and META["addresses"]["g2_entry"]["lr_other_file"] == "0x8abecc")
    ck("A26 H3 寄存器语义 json 说明：x1=ctx、u8[x1+0x3C]（含函数体 ldrb 依据）",
       "x1=ctx" in META["hooks"]["g2_entry"]["sample"]
       and "0x3c" in META["hooks"]["g2_entry"]["sample"].lower())


# ================================================================ B) H1
def test_h1():
    print("\n=== B) H1：Isp_common_StatPas 入口（magic 0xE1E1） ===")
    m = make_uc()
    init_regs(m)
    wx(m, 0, CTX)
    wx(m, 1, 0x1_16E5B000)
    wx(m, 30, LR_H1)
    run(m, C1, NEXT1)
    ck("B1 PC = 原 next %#x" % NEXT1, m.reg_read(UC_ARM64_REG_PC) == NEXT1,
       hex(m.reg_read(UC_ARM64_REG_PC)))
    ck("B2 SP = SP0 - 0x600（重放 StatPas prologue）",
       m.reg_read(UC_ARM64_REG_SP) == SP0 - 0x600, hex(m.reg_read(UC_ARM64_REG_SP)))
    ck("B3 x0(ctx)/x1/x30(LR) 保持（采集后未破坏）",
       xr(m, 0) == CTX and xr(m, 1) == 0x1_16E5B000 and xr(m, 30) == LR_H1)
    ck("B4 H1 magic=0xE1E1 / count=1 / idx=1",
       u32(m, HOLE + H1D["magic"]) == MAGIC1 and u32(m, HOLE + H1D["count"]) == 1
       and u32(m, HOLE + H1D["idx"]) == 1)
    s1 = slot_h1(m, 1)
    ck("B5 槽1 x0(ctx)/LR = 现场值", u64(m, s1) == CTX and u64(m, s1 + 8) == LR_H1)
    ck("B6 槽1 u32[ctx+8] = 0x11223344（PD 帧号）", u32(m, s1 + 0x10) == 0x11223344,
       hex(u32(m, s1 + 0x10)))
    ck("B7 槽1 u32[ctx+0xAEAC] = 0x55667788（PD 主数据哨兵）",
       u32(m, s1 + 0x14) == 0x55667788, hex(u32(m, s1 + 0x14)))
    ck("B8 槽1 u32[ctx+0x318] = 0x99AABBCC", u32(m, s1 + 0x18) == 0x99AABBCC,
       hex(u32(m, s1 + 0x18)))
    ck("B9 槽1 u32[VA 0x1_160B6658] 事件 = 0x00000002（H1 直采，不 hook）",
       u32(m, s1 + 0x1C) == 2, hex(u32(m, s1 + 0x1C)))
    ck("B10 H1 不写 H2 区（0x2120..0x21B0）与 H3 区（0x2200..0x2320）",
       not any(m.mem_read(HOLE + 0x2120, 0x90))
       and not any(m.mem_read(HOLE + 0x2200, 0x120)))
    ck("B11 H1 不写洞 0x2000 之前 / 0x2320 之后",
       not any(m.mem_read(HOLE, 0x2000))
       and not any(m.mem_read(HOLE + 0x2320, HOLE_MAP_SIZE - 0x2320)))

    # 连跑 9 次：x0 变化，验证 8 槽轮转
    m = make_uc()
    exp = {}
    for k in range(1, 10):
        init_regs(m)
        wx(m, 0, CTX + k * 0x2000)           # 保持 VA 0x1_... 高 32 位=1，且在映射区内
        wx(m, 1, 0x1_16E5B000)
        wx(m, 30, LR_H1)
        run(m, C1, NEXT1)
        exp[k & IDX_MASK] = CTX + k * 0x2000
    ck("B12 连跑 9 次：count=9 / idx=1（count 先 ++ 再 &7）",
       u32(m, HOLE + H1D["count"]) == 9 and u32(m, HOLE + H1D["idx"]) == 9 & IDX_MASK)
    ck("B13 8 槽 x0 轮转正确（槽 s = 最后一次 k&7==s 的 x0）",
       all(u64(m, slot_h1(m, s)) == exp[s] for s in range(8)))
    ck("B14 9 次后 H2/H3 区仍全零",
       not any(m.mem_read(HOLE + 0x2120, 0x90))
       and not any(m.mem_read(HOLE + 0x2200, 0x120)))

    # 坏 ctx 指针：范围检查不 deref、不 fault；x0/LR 仍记录，ctx 字段保持 0
    ok, detail = True, []
    for bad in (0, 0xDEADBEEF, 0x4_00001000, 0x2_00000000):
        mm = make_uc()
        init_regs(mm)
        wx(mm, 0, bad)
        wx(mm, 30, LR_H1)
        try:
            run(mm, C1, NEXT1)
        except UcError as e:
            ok = False
            detail.append("%#x->%s" % (bad, e))
            break
        s = slot_h1(mm, 1)
        ok &= (u32(mm, HOLE + H1D["magic"]) == MAGIC1 and u64(mm, s) == bad
               and u64(mm, s + 8) == LR_H1
               and u32(mm, s + 0x10) == 0 and u32(mm, s + 0x14) == 0
               and u32(mm, s + 0x18) == 0 and u32(mm, s + 0x1C) == 0)
    ck("B15 段外坏 ctx x0（0 / 0xDEADBEEF / 0x4_… / 0x2_…）不 fault、不 deref，"
       "仅 x0/LR 落盘", ok, ";".join(detail))
    # 边界（如实）：范围检查只校验段（高 32 位==1），0x1 段内非法指针仍会 deref 故障
    mm = make_uc()
    init_regs(mm)
    wx(mm, 0, 0x1_2FFFFFF0)
    wx(mm, 30, LR_H1)
    faulted = False
    try:
        run(mm, C1, NEXT1)
    except UcError:
        faulted = True
    ck("B16 边界：x0=0x1_2FFF…（0x1 段内但未映射）仍 deref → fault；"
       "范围检查=段级，与原函数 deref ctx 同风险（json 已注明）", faulted)


# ================================================================ C) H2
def test_h2():
    print("\n=== C) H2：fill thunk 0x8CB1B0（magic 0xE2E2） ===")
    m = make_uc()
    init_regs(m)
    wx(m, 30, LR_H2_VIDEO)
    run(m, C2, TARGET2)
    ck("C1 PC = fill 实现 %#x（原 b 目标）" % TARGET2,
       m.reg_read(UC_ARM64_REG_PC) == TARGET2, hex(m.reg_read(UC_ARM64_REG_PC)))
    ck("C2 H2 magic=0xE2E2 / count=1 / idx=1",
       u32(m, HOLE + H2D["magic"]) == MAGIC2 and u32(m, HOLE + H2D["count"]) == 1
       and u32(m, HOLE + H2D["idx"]) == 1)
    ck("C3 LR ring 槽1 = 视频 LR %#x（call-site 0x89E92C）" % LR_H2_VIDEO,
       u64(m, HOLE + H2D["ring"] + 8) == LR_H2_VIDEO)
    bv = (0x89E930 >> 4) & 0xF
    bin_addr = HOLE + H2D["hist"] + 4 * bv
    ck("C4 LR 直方图 bin((LR>>4)&0xF = %#x) = 1（视频类）" % bv, u32(m, bin_addr) == 1)
    ck("C5 x0/x1/x30 保持（无 deref、无重放指令）",
       xr(m, 0) == SENT[0] and xr(m, 1) == SENT[1] and xr(m, 30) == LR_H2_VIDEO)
    ck("C6 H2 不写 H1 区（0x2000..0x2120）与 H3 区（0x2200..0x2320）",
       not any(m.mem_read(HOLE + 0x2000, 0x120))
       and not any(m.mem_read(HOLE + 0x2200, 0x120)))

    # 视频 + 静照两类 LR
    m = make_uc()
    init_regs(m)
    wx(m, 30, LR_H2_STILL)
    run(m, C2, TARGET2)
    bs = (LR_H2_STILL >> 4) & 0xF
    ck("C7 静照 LR %#x → bin %#x 计数=1；视频 bin 仍 0（两类可区分）"
       % (LR_H2_STILL, bs),
       u32(m, HOLE + H2D["hist"] + 4 * bs) == 1
       and u32(m, HOLE + H2D["hist"] + 4 * bv) == 0
       and u64(m, HOLE + H2D["ring"] + 8) == LR_H2_STILL)

    # 连跑 9 次（同一视频 LR）→ ring 8 槽轮转 + hist 累计 9
    m = make_uc()
    for k in range(1, 10):
        init_regs(m)
        wx(m, 30, LR_H2_VIDEO)
        run(m, C2, TARGET2)
    ck("C8 连跑 9 次：count=9 / idx=1", u32(m, HOLE + H2D["count"]) == 9
       and u32(m, HOLE + H2D["idx"]) == 9 & IDX_MASK)
    ck("C9 8 槽 LR ring 全 = 视频 LR", all(
        u64(m, HOLE + H2D["ring"] + 8 * s) == LR_H2_VIDEO for s in range(8)))
    ck("C10 hist 视频 bin 累计 = 9", u32(m, HOLE + H2D["hist"] + 4 * bv) == 9)
    ck("C11 重入 9 次后 H1/H3 区仍全零",
       not any(m.mem_read(HOLE + 0x2000, 0x120))
       and not any(m.mem_read(HOLE + 0x2200, 0x120)))


# ================================================================ D) H3
def test_h3():
    print("\n=== D) H3：G2 入口 0x89B050（magic 0xE3E3） ===")
    m = make_uc()
    init_regs(m)
    wx(m, 0, DESC_DUMMY)
    wx(m, 1, CTX)
    wx(m, 30, LR_H3_VIDEO)
    run(m, C3, NEXT3)
    ck("D1 PC = 原 next %#x" % NEXT3, m.reg_read(UC_ARM64_REG_PC) == NEXT3,
       hex(m.reg_read(UC_ARM64_REG_PC)))
    ck("D2 x2 = 0（重放 mov x2,#0）/ x0/x1/x30 保持",
       xr(m, 2) == 0 and xr(m, 0) == DESC_DUMMY and xr(m, 1) == CTX
       and xr(m, 30) == LR_H3_VIDEO)
    ck("D3 H3 magic=0xE3E3 / count=1 / idx=1",
       u32(m, HOLE + H3D["magic"]) == MAGIC3 and u32(m, HOLE + H3D["count"]) == 1
       and u32(m, HOLE + H3D["idx"]) == 1)
    s1 = slot_h3(m, 1)
    ck("D4 槽1 LR/x0(desc)/x1(ctx) = 现场值",
       u64(m, s1) == LR_H3_VIDEO and u64(m, s1 + 8) == DESC_DUMMY
       and u64(m, s1 + 0x10) == CTX)
    ck("D5 槽1 ctx 标志 u32[[ctx+0x3C]..+0x3F] = 0x04030201（低字节=u8[x1+0x3C]=1）",
       u32(m, s1 + 0x18) == 0x04030201, hex(u32(m, s1 + 0x18)))
    ck("D6 H3 不写 H1 区（0x2000..0x2120）与 H2 区（0x2120..0x21B0）",
       not any(m.mem_read(HOLE + 0x2000, 0x120))
       and not any(m.mem_read(HOLE + 0x2120, 0x90)))

    # 连跑 9 次：x1 变化（ctx 基址轮转）
    m = make_uc()
    exp = {}
    for k in range(1, 10):
        init_regs(m)
        wx(m, 0, DESC_DUMMY + k * 0x100)
        wx(m, 1, CTX + k * 0x2000)
        wx(m, 30, LR_H3_OTHER)
        m.mem_write(CTX + k * 0x2000 + 0x3C, bytes([k, k + 1, k + 2, k + 3]))
        run(m, C3, NEXT3)
        exp[k & IDX_MASK] = (CTX + k * 0x2000, LR_H3_OTHER)
    ck("D7 连跑 9 次：count=9 / idx=1（count 先 ++ 再 &7）",
       u32(m, HOLE + H3D["count"]) == 9 and u32(m, HOLE + H3D["idx"]) == 9 & IDX_MASK)
    ck("D8 8 槽 x1/LR 轮转正确", all(
        u64(m, slot_h3(m, s) + 0x10) == exp[s][0]
        and u64(m, slot_h3(m, s)) == exp[s][1] for s in range(8)))
    ck("D9 H1/H2 区在 H3 连跑后仍全零",
       not any(m.mem_read(HOLE + 0x2000, 0x120))
       and not any(m.mem_read(HOLE + 0x2120, 0x90)))

    # 坏 x1：范围检查不 deref、不 fault；LR/x0/x1 仍记录，标志保持 0
    ok, detail = True, []
    for bad in (0, 0xDEADBEEF, 0x4_00001000, 0x2_00000000):
        mm = make_uc()
        init_regs(mm)
        wx(mm, 0, DESC_DUMMY)
        wx(mm, 1, bad)
        wx(mm, 30, LR_H3_VIDEO)
        try:
            run(mm, C3, NEXT3)
        except UcError as e:
            ok = False
            detail.append("%#x->%s" % (bad, e))
            break
        s = slot_h3(mm, 1)
        ok &= (u64(mm, s) == LR_H3_VIDEO and u64(mm, s + 8) == DESC_DUMMY
               and u64(mm, s + 0x10) == bad and u32(mm, s + 0x18) == 0)
    ck("D10 段外坏 x1（0 / 0xDEADBEEF / 0x4_… / 0x2_…）不 fault、不取标志，"
       "仅 LR/x0/x1 落盘", ok, ";".join(detail))
    mm = make_uc()
    init_regs(mm)
    wx(mm, 0, DESC_DUMMY)
    wx(mm, 1, 0x1_2FFFFFF0)
    wx(mm, 30, LR_H3_VIDEO)
    faulted = False
    try:
        run(mm, C3, NEXT3)
    except UcError:
        faulted = True
    ck("D11 边界：x1=0x1_2FFF…（0x1 段内但未映射）仍 deref → fault；"
       "范围检查=段级，与原函数 ldrb [x1+0x3C] 同风险", faulted)


# ================================================================ E) 集成
def test_integration():
    print("\n=== E) 集成：三 cave 共洞互不污染 ===")
    m = make_uc()
    init_regs(m)
    wx(m, 0, CTX)
    wx(m, 30, LR_H1)
    run(m, C1, NEXT1)
    init_regs(m)
    wx(m, 30, LR_H2_VIDEO)
    run(m, C2, TARGET2)
    init_regs(m)
    wx(m, 0, DESC_DUMMY)
    wx(m, 1, CTX)
    wx(m, 30, LR_H3_VIDEO)
    run(m, C3, NEXT3)
    ck("E1 三个 magic/count 同时正确（0xE1E1/1、0xE2E2/1、0xE3E3/1）",
       u32(m, HOLE + H1D["magic"]) == MAGIC1 and u32(m, HOLE + H1D["count"]) == 1
       and u32(m, HOLE + H2D["magic"]) == MAGIC2 and u32(m, HOLE + H2D["count"]) == 1
       and u32(m, HOLE + H3D["magic"]) == MAGIC3 and u32(m, HOLE + H3D["count"]) == 1)
    ck("E2 H1 槽值未被 H2/H3 覆盖（槽1 x0/ctx+8 仍正确）",
       u64(m, slot_h1(m, 1)) == CTX and u32(m, slot_h1(m, 1) + 0x10) == 0x11223344)
    ck("E3 H2 LR ring / H3 槽值未被 H1 覆盖",
       u64(m, HOLE + H2D["ring"] + 8) == LR_H2_VIDEO
       and u64(m, slot_h3(m, 1)) == LR_H3_VIDEO
       and u32(m, slot_h3(m, 1) + 0x18) == 0x04030201)
    # 全洞差分：只有 0x2000..0x2310 被写
    tail = m.mem_read(HOLE + 0x2320, HOLE_MAP_SIZE - 0x2320)
    head = m.mem_read(HOLE, 0x2000)
    ck("E4 全洞只有 0x2000..0x2310 被写（<0x2000 与 >=0x2320 全零）",
       not any(head) and not any(tail))
    ck("E5 洞内 0x2310..0x2320（H3 槽 7 之后）全零（写面未越界）",
       not any(m.mem_read(HOLE + 0x2310, 0x10)))
    ck("E6 三 cave 代码来自同一 cave_merged.bin 且 VA 连续映射",
       CAVE[C1_OFF:C1_OFF + C1L] == CAVE_CODE1
       and CAVE[C2_OFF:C2_OFF + C2L] == CAVE_CODE2
       and CAVE[C3_OFF:C3_OFF + C3L] == CAVE_CODE3
       and C2_OFF == C1L + (C2 - C1 - C1L))


def main():
    print("=== v7.0 unicorn_test（Unicorn %s）===" % __import__("unicorn").__version__)
    test_package()
    test_h1()
    test_h2()
    test_h3()
    test_integration()
    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

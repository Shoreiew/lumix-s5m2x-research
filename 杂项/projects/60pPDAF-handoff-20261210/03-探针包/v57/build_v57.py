#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v57.py -- v5.7「填充目标/时序探针」构建（纯离线；不连相机/不碰 USB）

目标（◆ 静态 + v5.6 实测）：60p 录制中填充写者确实执行了（v5.6：thunk 21 次/30s，
LR=file 0x89E930 视频路径；msg+4=0x204502.. 非 0 ⇒ memcpy 应已执行），但 End 消费的
记录池记录（0x1_17B74398+n*0x22B8，5 槽 cmd2）`+0x1C6C=0`。本包判定两件事：
  ① 填充 memcpy **完成后**的目标记录池与内容（x22 落在哪个池？memcpy 结果在不在）；
  ② Begin memset **之前**记录门值（u32[record+0x1C6C] 是否非 0 ⇒ 已被填充写过、随后被 memset 清掉）。

写者实现（◆ 本包构建时逐字断言自 work/compress_pr_app.bin）：
  file 0xD4BB90 内 file 0xD4BCAC..0xD4BCCC：
    0xD4BCAC mov w0,#0x22B8        ; 记录大小
    0xD4BCB0 adrp x2,0x1_1D782000
    0xD4BCB4 ldr x22,[x2,#0xF8]    ; = u64[VA 0x1_1D7820F8] 池全局指针
    0xD4BCB8 umaddl x22,w1,w0,x22  ; x22 = 池基 + idx*0x22B8
    0xD4BCBC mov x2,#0x120
    0xD4BCC0 mov x1,x19            ; msg
    0xD4BCC4 mov x0,#0x1C68
    0xD4BCC8 add x0,x22,x0
    0xD4BCCC bl memcpy(veneer 0x1CA370A4)   ; memcpy(x22+0x1C68, msg, 0x120)
    0xD4BCD0 mov x1,#0x2200        ; ★ hook D 站点（memcpy 之后）
    0xD4BCD4 add x1,x22,x1
  ⇒ memcpy 后 u32[x22+0x1C6C] = u32[msg+4] ≠ 0（v5.6 实测 msg+4=0x204502..）。

Begin（End 消费的记录来自它）：
  file 0xD3B080，0xD3B514 `mov x0,x23`（★ hook E 站点；x23=record）
  0xD3B518 bl memset(veneer 0x1CA3625C)     ; memset(record, 0, 0x22B8)
  0xD3B51C..0xD3B528 mov x2,#0xD20; mov x1,x20; mov x0,x23; bl memcpy ; 只拷 plan 0xD20B

两个 hook + 两个 cave（4 desc，NEW<=0x400，MB_FLAGS=1）：
  D) 站点 file 0xD4BCD0：原指令 = `mov x1,#0x2200`（◆ 镜像原字 0xD2844001，LE 014084d2）。
     4B 替换 b cave_d。cave_d 采样：
       magic 0xBDBD@0x800 / count@0x804（count++ 后 idx=count&7）
       0x840+idx*8 = x22（本次 memcpy 的目标记录）
       0x880+idx*8 = u64[VA 0x1_1D7820F8]（池全局指针；固定数据地址读取）
       0x8C0+idx*4 = u32[x22]        0x8E0+idx*4 = u32[x22+4]
       0x900+idx*4 = u32[x22+0x1C68] 0x920+idx*4 = u32[x22+0x1C6C]（memcpy 结果门）
     重放原指令 mov x1,#0x2200，b 0xD4BCD4。
  E) 站点 file 0xD3B514：原指令 = `mov x0,x23`（◆ 镜像原字 0xAA1703E0，LE e00317aa）。
     4B 替换 b cave_e。cave_e 采样：
       magic 0xBEBE@0x940 / count@0x944（idx=count&7）
       0x980+idx*8 = x23（Begin 的 record 指针）
       0x9C0+idx*4 = u32[x23+0x1C6C]（★ memset 前门值：非 0 ⇒ 填充早写过、被 memset 清掉）
       0x9E0+idx*4 = u32[x23+0xC98]（pas[0] 交叉核对）
     重放原指令 mov x0,x23，b 0xD3B518。

cave 选址（◆ 镜像断言 stock 全零）：
  stock 零区 file 0x1B78..0x3000 全零（0x19BC..0x1B78 是 veneer 表，非零，禁止覆盖）。
  历史 cave：v5.4 0x1DC0..0x1E84、v5.5 0x1E90..0x1F6C、v5.6 0x1B80/0x1C40/0x1CE0。
  本包：cave_d file 0x1F80..0x2018（152B）、cave_e file 0x2040..0x20C0（128B）。
  ⚠ 与任务的偏差（如实说明）：任务行文「file 0x1F80（≤0x80B）与 0x2000（≤0x80B）」；
  实测 cave_d 在**保留全部规定采样字段 + 两条范围/重放约束**下最短 37 条 = 148B = 0x94 > 0x80B，
  放不进 0x1F80..0x2000，故 cave_d 仍起始 0x1F80（跨 0x2000 页界到 0x2014），
  cave_e 顺延到 **0x2040**（64B 对齐、独立 cache line），全段 stock 零断言通过。

洞（PA 0x4_1A000000 / VA 0x1_1A000000）：本包只写 0x800..0xA00，read 只读该段。
  cave_d：0x800/0x804 + 0x840/0x880 + 0x8C0/0x8E0/0x900/0x920（各 8 组）
  cave_e：0x940/0x944 + 0x980 + 0x9C0/0x9E0（各 8 组）

运行：.venv-mac/bin/python work/s9port/probe/v57/build_v57.py
"""
import hashlib
import json
import struct
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
APP = ROOT / "work" / "compress_pr_app.bin"

# ---------------- 地址常量（◆ 静态结论） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
POOL_GLOBAL_VA = 0x1_1D7820F8          # u64[此地址] = 池全局指针（写者 0xD4BCB4）
POOL_GLOBAL_PAGE = POOL_GLOBAL_VA & ~0xFFF

# End 消费的 cmd2 记录池（v5.5）：0x1_17B74398 + n*0x22B8（5 槽）
CMD2_POOL = dict(base=0x1_17B74398, step=0x22B8, slots=5,
                 win=[0x1_17B74000, 0x1_17B80000])
# 填充范围守卫：x22/x23 ∈ [0x1_0F000000, 0x1_40000000)（v5.5 同语义；
# 边界对齐 2^24 ⇒ 可用 lsr#24 / sub #0x10F / cmp #0x31 精确判定）
GUARD = dict(lo=0x1_0F000000, hi=0x1_40000000,
             shift=24, sub=0x10F, span=0x31)

# ---------------- cave 选址（stock 零区） ----------------
STOCK_ZERO = (0x1B78, 0x3000)          # 0x1B78..0x3000 stock 全零（镜像断言）
VENEER_TABLE = (0x19BC, 0x1B78)        # stock 非零，禁止覆盖
V54_CAVE = (0x1DC0, 0x1E84)
V55_CAVE = (0x1E90, 0x1F6C)
V56_CAVES = [(0x1B80, 0x1C34), (0x1C40, 0x1CDC), (0x1CE0, 0x1D5C)]

CAVE_LAYOUT = {
    "d": dict(file=0x1F80, max_end=0x2018),   # 实际 152B
    "e": dict(file=0x2040, max_end=0x20C0),   # 实际 128B
}

# ---------------- 两个 hook 站点（原字节从镜像断言） ----------------
HOOKS = {
    "d": dict(
        name="fill_after_memcpy", file=0xD4BCD0,
        orig_expect=0xD2844001,        # mov x1, #0x2200
        replay_expect=0xD2844001,
        orig_asm="mov x1, #0x2200",
        replay="replay_then_next",
        next_file=0xD4BCD4,            # add x1,x22,x1
        next_word_expect=0x8B0102C1,
        cave_key="d",
    ),
    "e": dict(
        name="begin_before_memset", file=0xD3B514,
        orig_expect=0xAA1703E0,        # mov x0, x23
        replay_expect=0xAA1703E0,
        orig_asm="mov x0, x23",
        replay="replay_then_next",
        next_file=0xD3B518,            # bl memset(veneer 0x1CA3625C)
        next_word_expect=0x97CB1351,
        cave_key="e",
    ),
}

# 站点上下文逐字断言（防镜像漂移）
HOOK_CTX = {
    "d": [
        (0xD4BCAC, 0x52845700, "mov w0,#0x22B8（记录大小）"),
        (0xD4BCB0, 0xB0000002, "adrp x2,#0x1_1D782000"),
        (0xD4BCB4, 0xF9407C56, "ldr x22,[x2,#0xF8]  ← u64[0x1_1D7820F8]"),
        (0xD4BCB8, 0x9BA05836, "umaddl x22,w1,w0,x22  ← 池基+idx*0x22B8"),
        (0xD4BCBC, 0xD2802402, "mov x2,#0x120"),
        (0xD4BCC0, 0xAA1303E1, "mov x1,x19（msg）"),
        (0xD4BCC4, 0xD2838D00, "mov x0,#0x1C68"),
        (0xD4BCC8, 0x8B0002C0, "add x0,x22,x0"),
        (0xD4BCCC, 0x97CAD4F6, "bl memcpy（veneer 0x1_1CA370A4）"),
        (0xD4BCD0, 0xD2844001, "mov x1,#0x2200  <- hook D 站点"),
        (0xD4BCD4, 0x8B0102C1, "add x1,x22,x1（原 next）"),
        (0xD4BCD8, 0xF910BED5, "str x21,[x22,#0x2178]"),
        (0xD4BCDC, 0xA9400E82, "ldp x2,x3,[x20]"),
    ],
    "e": [
        (0xD3B4F8, 0x52800001, "mov w1,#0（memset 值）"),
        (0xD3B4FC, 0xB9406FE0, "ldr w0,[sp,#0x6C]"),
        (0xD3B500, 0x2A005260, "orr w0,w19,w0,lsl#20"),
        (0xD3B504, 0x1A9F07F3, "cset w19,ne"),
        (0xD3B508, 0x11000673, "add w19,w19,#1"),
        (0xD3B50C, 0x2A164273, "orr w19,w19,w22,lsl#16"),
        (0xD3B510, 0x2A000273, "orr w19,w19,w0"),
        (0xD3B514, 0xAA1703E0, "mov x0,x23  <- hook E 站点（x23=record）"),
        (0xD3B518, 0x97CB1351, "bl memset（veneer 0x1_1CA3625C，0x22B8B）"),
        (0xD3B51C, 0xD281A402, "mov x2,#0xD20（Begin 的 memcpy 长度）"),
        (0xD3B520, 0xAA1403E1, "mov x1,x20（plan）"),
        (0xD3B524, 0xAA1703E0, "mov x0,x23（record）"),
        (0xD3B528, 0x97CB16DF, "bl memcpy（veneer 0x1_1CA370A4）"),
    ],
}

# ---------------- 洞字段布局（本包只写 0x800..0xA00） ----------------
IDX = dict(
    d_magic=0x800, d_count=0x804, d_idx=0x808,
    d_x22=0x840, d_glob=0x880,
    d_u0=0x8C0, d_u4=0x8E0, d_u1c68=0x900, d_u1c6c=0x920,
    d_flush=(0x800, 0xA00),
    e_magic=0x940, e_count=0x944, e_idx=0x948,
    e_x23=0x980, e_gate=0x9C0, e_c98=0x9E0,
    e_flush=(0x940, 0xA00),
    hole_begin=0x800, hole_end=0xA00,
)
MAGIC_D = 0xBDBD
MAGIC_E = 0xBEBE
IDX_MASK = 7

# ================================================================ cave 汇编
# 约定：只用 x10-x17 scratch（调用者保存），不动 x0-x9/x18/x19-x30/SP；无栈帧；
#       不读写栈；magic/count 最先落盘并立刻 dc civac + dsb ish；
#       范围守卫 [0x1_0F000000,0x1_40000000) 在一切 deref 之前。
# adrp 占位：0xDEAD00xx（tag=(w>>8)&0xFF, rd=w&0x1F）；长 b 占位 0xBEEF00xx。

ASM_D = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 0x1_1A000000（build 编码） */
    .word   0xDEAD0111                  /* adrp x17, 池全局指针页 0x1_1D782000 */
    add     x14, x10, #0x800            /* 洞 + 0x800 = magic/count 行 */
    movz    w13, #0xBDBD
    ldr     w12, [x14, #4]              /* 旧 count */
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0x800 magic / 0x804 count++（一条 store pair） */
    and     w13, w12, #7                /* idx = count & 7 */
    dc      civac, x14                  /* magic/count 先落盘 */
    dsb     ish
    ldr     x16, [x17, #0xF8]           /* = u64[VA 0x1_1D7820F8] 池全局指针 */
    add     x11, x14, #0x40             /* 0x840 */
    add     x11, x11, x13, lsl #3
    str     x22, [x11]                  /* 0x840+idx*8 = x22（memcpy 目标记录） */
    str     x16, [x11, #0x40]           /* 0x880+idx*8 = 池全局指针 */
    add     x12, x14, #0xC0             /* 0x8C0 */
    add     x12, x12, x13, lsl #2
    /* 范围守卫：x22 ∈ [0x1_0F000000, 0x1_40000000)（2^24 边界精确对齐） */
    lsr     x15, x22, #24
    sub     x15, x15, #0x10F
    cmp     x15, #0x31
    b.hs    .LskipD
    ldr     w15, [x22]
    str     w15, [x12]                  /* 0x8C0+idx*4 = u32[x22] */
    ldr     w15, [x22, #4]
    str     w15, [x12, #0x20]           /* 0x8E0+idx*4 = u32[x22+4] */
    ldr     w15, [x22, #0x1C68]
    str     w15, [x12, #0x40]           /* 0x900+idx*4 = u32[x22+0x1C68]（memcpy 结果） */
    ldr     w15, [x22, #0x1C6C]
    str     w15, [x12, #0x60]           /* 0x920+idx*4 = u32[x22+0x1C6C]（★填充门） */
.LskipD:
    add     x15, x14, #0x140            /* 0xA00 */
.LflushD:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .LflushD
    dsb     ish
    .word   0xD2844001                  /* 重放原指令 mov x1,#0x2200 */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BCD4 */
"""

ASM_E = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 0x1_1A000000（build 编码） */
    add     x14, x10, #0x940            /* 洞 + 0x940 = magic/count 行 */
    movz    w13, #0xBEBE
    ldr     w12, [x14, #4]
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0x940 magic / 0x944 count++ */
    and     w13, w12, #7                /* idx */
    dc      civac, x14
    dsb     ish
    add     x11, x14, #0x40             /* 0x980 */
    add     x11, x11, x13, lsl #3
    str     x23, [x11]                  /* 0x980+idx*8 = x23（Begin 的 record） */
    add     x12, x14, #0x80             /* 0x9C0 */
    add     x12, x12, x13, lsl #2
    /* 范围守卫：x23 ∈ [0x1_0F000000, 0x1_40000000) */
    lsr     x15, x23, #24
    sub     x15, x15, #0x10F
    cmp     x15, #0x31
    b.hs    .LskipE
    ldr     w15, [x23, #0x1C6C]
    str     w15, [x12]                  /* 0x9C0+idx*4 = u32[x23+0x1C6C]（★memset 前门值） */
    ldr     w15, [x23, #0xC98]
    str     w15, [x12, #0x20]           /* 0x9E0+idx*4 = u32[x23+0xC98]（pas[0] 交叉） */
.LskipE:
    add     x15, x14, #0xC0             /* 0xA00 */
.LflushE:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .LflushE
    dsb     ish
    .word   0xAA1703E0                  /* 重放原指令 mov x0,x23 */
    .word   0xBEEF0000                  /* b 原 next file 0xD3B518 */
"""

ADRP_TARGETS = {0: HOLE["va"], 1: POOL_GLOBAL_PAGE}
ADRP_MAGIC = 0xDEAD0000
BR_MAGIC = 0xBEEF0000


# ---------------------------------------------------------------- encoders
def enc_adrp(pc, target_page, rd):
    assert target_page & 0xFFF == 0, hex(target_page)
    imm = (target_page - (pc & ~0xFFF)) >> 12
    assert -(1 << 20) <= imm < (1 << 20), (hex(pc), hex(target_page), imm)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | (rd & 0x1F)


def enc_b(pc, target):
    assert pc & 3 == 0 and target & 3 == 0
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x14000000 | (imm & 0x03FFFFFF)


def dec_b_target(pc, word):
    assert (word & 0xFC000000) == 0x14000000, hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def dec_adrp_target(pc, word):
    assert (word & 0x9F000000) == 0x90000000, hex(word)
    imm = (((word >> 5) & 0x7FFFF) << 2) | ((word >> 29) & 3)
    if imm & (1 << 20):
        imm -= 1 << 21
    return (pc & ~0xFFF) + (imm << 12)


def assemble(asm):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        s, o = td / "c.s", td / "c.o"
        s.write_text(asm)
        subprocess.run(["xcrun", "clang", "-target", "aarch64-none-elf", "-c",
                        "-o", str(o), str(s)], check=True)
        d = o.read_bytes()
        e_shoff = struct.unpack_from("<Q", d, 0x28)[0]
        es, en, si = struct.unpack_from("<HHH", d, 0x3A)
        shs = [struct.unpack_from("<IIQQQQIIQQ", d, e_shoff + i * es) for i in range(en)]
        names = d[shs[si][4]:shs[si][4] + shs[si][5]]
        for sh in shs:
            nm = names[sh[0]:names.find(b"\0", sh[0])].decode()
            if nm == ".text":
                return d[sh[4]:sh[4] + sh[5]]
    raise SystemExit("no .text")


def patch_words(code, base_va, br_targets):
    out = bytearray(code)
    na = nb = 0
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if (w & 0xFFFF0000) == ADRP_MAGIC:
            tag, rd = (w >> 8) & 0xFF, w & 0x1F
            assert tag in ADRP_TARGETS, tag
            struct.pack_into("<I", out, i, enc_adrp(pc, ADRP_TARGETS[tag], rd))
            na += 1
        elif (w & 0xFFFF0000) == BR_MAGIC:
            tag = w & 0xFF
            assert tag in br_targets, (tag, br_targets)
            struct.pack_into("<I", out, i, enc_b(pc, br_targets[tag]))
            nb += 1
    assert nb == len(br_targets), (nb, br_targets)
    return bytes(out), na, nb


# ---------------------------------------------------------------- 指令级静态审计
def audit_cave(kind, code, cave_va):
    """capstone 逐指令审计：adrp 页 / 守卫位置 / 洞写白名单 / deref 顺序 / 重放+尾 b / 无栈。"""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64_const import ARM64_OP_MEM, ARM64_OP_REG

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    ins = list(md.disasm(code, cave_va))
    assert len(ins) * 4 == len(code), (len(ins), len(code))
    norm = [x.mnemonic + " " + x.op_str.replace(" ", "").lower() for x in ins]
    is_d = kind == "d"
    ptr = "x22" if is_d else "x23"

    # 0) 第一条必须是 adrp 洞页；D 第二条 adrp 池全局页
    pages = [x.operands[1].imm for x in ins if x.mnemonic == "adrp"]
    if is_d:
        assert pages == [HOLE["va"], POOL_GLOBAL_PAGE], [hex(p) for p in pages]
    else:
        assert pages == [HOLE["va"]], [hex(p) for p in pages]
    dc_idx = [i for i, x in enumerate(ins) if x.mnemonic == "dc"]
    dsb_idx = [i for i, x in enumerate(ins) if x.mnemonic == "dsb"]
    assert len(dc_idx) == 2 and len(dsb_idx) == 2, (dc_idx, dsb_idx)
    assert dc_idx[0] < dsb_idx[0] < dc_idx[1] < dsb_idx[1], (dc_idx, dsb_idx)

    # 1) magic/count：stp w13,w12,[x14] 一条写双字，且 add x14,x10,#0x800/0x940 在其前
    stp_i = [i for i in range(len(ins)) if ins[i].mnemonic == "stp"
             and "[x14]" in ins[i].op_str and ins[i].op_str.startswith("w13, w12")]
    assert len(stp_i) == 1, stp_i
    magic_i = stp_i[0]
    assert magic_i < dc_idx[0], (magic_i, dc_idx[0])
    add14 = [i for i in range(len(ins)) if ins[i].mnemonic == "add"
             and norm[i] == "add x14,x10,#0x%x" % (0x800 if is_d else 0x940)]
    assert len(add14) == 1 and add14[0] < magic_i, (add14, magic_i)
    # 旧 count 读（ldr w12,[x14,#4]）
    assert "ldr w12,[x14,#4]" in norm, [n for n in norm if "w12" in n]
    # magic 常量（clang 会把 movz 别名成 mov）
    mv = MAGIC_D if is_d else MAGIC_E
    assert "mov w13,#0x%x" % mv in norm or "movz w13,#0x%x" % mv in norm, norm

    # 2) 槽基地址计算（静态锁定 0x840/0x880 与 0x8C0/0x8E0/0x900/0x920）
    want_adds = (["add x11,x14,#0x40", "add x11,x11,x13,lsl#3",
                  "add x12,x14,#0xc0", "add x12,x12,x13,lsl#2"] if is_d else
                 ["add x11,x14,#0x40", "add x11,x11,x13,lsl#3",
                  "add x12,x14,#0x80", "add x12,x12,x13,lsl#2"])
    for w in want_adds:
        assert w in norm, (w, [n for n in norm if n.startswith("add ")])
    assert "add x15,x14,#0x%x" % (0x140 if is_d else 0xC0) in norm  # flush 终点

    # 3) 范围守卫（lsr ptr,#24 / sub x15,x15,#0x10F / cmp x15,#0x31 / b.hs），deref 全在其后
    gi = [i for i in range(len(ins)) if norm[i] == "lsr x15,%s,#0x18" % ptr]
    assert len(gi) == 1, gi
    g = gi[0]
    assert norm[g + 1] == "sub x15,x15,#0x10f" and norm[g + 2] == "cmp x15,#0x31" \
        and ins[g + 3].mnemonic == "b.hs", norm[g:g + 4]
    assert dc_idx[0] < g, (dc_idx[0], g)

    # 4) 洞写白名单（store 基址 -> 立即数偏移）与 deref / 固定读分类
    stores, deref, fixed, count_read = [], [], [], []
    for i, x in enumerate(ins):
        for op in x.operands:
            if op.type != ARM64_OP_MEM:
                continue
            base, disp = x.reg_name(op.mem.base), op.mem.disp & 0xFFFFFFFF
            isw = x.mnemonic.startswith("st")
            if isw:
                stores.append((base, disp))
            elif base == ptr:
                deref.append((i, base, disp, x.mnemonic))     # 记录指针 deref（守卫后）
            elif base == "x17":
                fixed.append((i, base, disp, x.mnemonic))     # 池全局指针固定数据读
            else:
                count_read.append((i, base, disp, x.mnemonic))  # 洞 count 读
    want_stores = ([("x14", 0), ("x11", 0), ("x11", 0x40),
                    ("x12", 0), ("x12", 0x20), ("x12", 0x40), ("x12", 0x60)] if is_d else
                   [("x14", 0), ("x11", 0), ("x12", 0), ("x12", 0x20)])
    assert sorted(stores) == sorted(want_stores), (sorted(stores), sorted(want_stores))
    # count 读走洞指针（x14；不 deref 池）
    assert len(count_read) == 1 and count_read[0][1] == "x14" and count_read[0][2] == 4, count_read
    # deref：全部在守卫之后
    assert deref and min(i for i, *_ in deref) > g, deref
    if is_d:
        assert sorted((b, d) for _, b, d, _ in deref) == \
            [("x22", 0), ("x22", 4), ("x22", 0x1C68), ("x22", 0x1C6C)], deref
        # 池全局指针：adrp 页 + 0xF8 固定数据读（不需要守卫；非记录指针）
        assert len(fixed) == 1 and fixed[0][2] == 0xF8, fixed
    else:
        assert sorted((b, d) for _, b, d, _ in deref) == \
            [("x23", 0xC98), ("x23", 0x1C6C)], deref
        assert fixed == [], fixed

    # 5) 寄存器写白名单：scratch x10-x17 + 重放语义（D: x1；E: x0）
    writes_regs = set()
    for x in ins:
        if x.operands and x.operands[0].type == ARM64_OP_REG and \
                x.mnemonic in ("movz", "and", "add", "sub", "lsr", "ldr", "ldrh",
                               "stp", "adrp", "mov"):
            writes_regs.add(x.reg_name(x.operands[0].reg))
    forbidden = {"x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9",
                 "x18", "x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26",
                 "x27", "x28", "x29", "x30", "sp"}
    forbidden -= {"x1"} if is_d else {"x0"}
    bad = writes_regs & forbidden
    assert not bad, ("改动了禁改寄存器", sorted(writes_regs))
    allowed = {"x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17",
               "w11", "w12", "w13", "w15", "x0", "x1"}
    for rn in writes_regs:
        assert rn in allowed, ("scratch 白名单外", rn)
    assert not any(x.mnemonic in ("msr",) for x in ins)
    assert not any("[sp" in x.op_str or "sp, " in x.op_str for x in ins), "cave 不得动栈"

    # 6) 重放原指令 + 尾 b
    replay = struct.unpack_from("<I", code, len(code) - 8)[0]
    last = struct.unpack_from("<I", code, len(code) - 4)[0]
    tail_pc = cave_va + len(code) - 4
    assert replay == HOOKS[kind]["replay_expect"], hex(replay)
    assert ins[-2].mnemonic == "mov", ins[-2].mnemonic
    assert dec_b_target(tail_pc, last) == HOOKS[kind]["next_file"] + APP_VA
    cond = [(i, (x.operands[-1].imm - cave_va) // 4, x.mnemonic)
            for i, x in enumerate(ins) if x.mnemonic.startswith("b.") ]
    for i, t, mn in cond:
        assert 0 <= t < len(ins), ("branch out", i, t)
    return dict(insn=len(ins), code_len=len(code),
                adrp_pages=[hex(p) for p in pages],
                dc_civac=len(dc_idx), dsb=len(dsb_idx),
                guard=dict(idx=g, shift=GUARD["shift"],
                           lo_sub=hex(GUARD["sub"]), span=hex(GUARD["span"])),
                deref_reads=[(i, b, hex(d), mn) for i, b, d, mn in deref],
                conditional_branches=[(i, t, mn) for i, t, mn in cond],
                replay=hex(replay), tail_b=hex(dec_b_target(tail_pc, last)),
                writes_regs=sorted(writes_regs))


# ---------------------------------------------------------------- 构建主流程
def main():
    img = APP.read_bytes()
    sha = hashlib.sha256(img).hexdigest()
    assert len(img) == APP_SIZE, len(img)
    assert sha == APP_SHA256, sha

    # ---- 0) 站点原字节从镜像断言 ----
    print("=== 0) hook 站点原字节（从 work/compress_pr_app.bin 断言）===")
    site_words = {}
    for k, h in HOOKS.items():
        w = struct.unpack_from("<I", img, h["file"])[0]
        assert w == h["orig_expect"], (k, hex(w), hex(h["orig_expect"]))
        site_words[k] = w
        h["orig_le"] = w.to_bytes(4, "little").hex()
        h["site_va"] = APP_VA + h["file"]
        h["site_pa"] = APP_PA + h["file"]
        nw = struct.unpack_from("<I", img, h["next_file"])[0]
        h["next_word"] = nw
        assert nw == h["next_word_expect"], (k, hex(nw))
        h["next_va"] = APP_VA + h["next_file"]
        print("  %-2s file %#08X VA %#011X PA %#011X orig %s (%s)  next file %#08X (%s)"
              % (k, h["file"], h["site_va"], h["site_pa"], h["orig_le"], h["orig_asm"],
                 h["next_file"], hex(nw)))
        for f, ew, note in HOOK_CTX[k]:
            aw = struct.unpack_from("<I", img, f)[0]
            assert aw == ew, (k, hex(f), hex(aw), hex(ew))
    # 写者 fill 块：adrp x2 页 +0xF8 = 池全局 VA；umaddl step = 0x22B8
    adrp_w = struct.unpack_from("<I", img, 0xD4BCB0)[0]
    assert dec_adrp_target(APP_VA + 0xD4BCB0, adrp_w) + 0xF8 == POOL_GLOBAL_VA
    assert struct.unpack_from("<I", img, 0xD4BCAC)[0] == 0x52845700   # mov w0,#0x22B8
    print("  写者 adrp@0xD4BCB0 页 + 0xF8 = %#x（=池全局指针 VA）OK" % POOL_GLOBAL_VA)

    # ---- 1) cave 选址：stock 零区断言 ----
    print("\n=== 1) cave 选址（stock 零填充 + capstone 审计）===")
    assert any(img[i] for i in range(*VENEER_TABLE)), "veneer 表应为非零（选址判断依据）"
    assert not any(img[STOCK_ZERO[0]:STOCK_ZERO[1]]), "0x1B78..0x3000 应为 stock 零填充"
    print("  0x19BC..0x1B78 = veneer 表（stock 非零，避开）；0x1B78..0x3000 stock 全零 OK")
    for lo, hi, tag in [(V54_CAVE[0], V54_CAVE[1], "v5.4"), (V55_CAVE[0], V55_CAVE[1], "v5.5")] + \
                       [(a, b, "v5.6") for a, b in V56_CAVES]:
        print("  避开 %s cave %#06X..%#06X" % (tag, lo, hi))
    assert CAVE_LAYOUT["d"]["file"] >= V55_CAVE[1], "cave_d 与 v5.5 cave 重叠"
    assert CAVE_LAYOUT["e"]["file"] >= CAVE_LAYOUT["d"]["max_end"], "cave_e 与 cave_d 重叠"

    order = [("d", ASM_D, {0: HOLE["va"], 1: POOL_GLOBAL_PAGE},
              {0: APP_VA + HOOKS["d"]["next_file"]}),
             ("e", ASM_E, {0: HOLE["va"]},
              {0: APP_VA + HOOKS["e"]["next_file"]})]
    caves, audits, cave_bins = {}, {}, {}
    for kind, asm, adrp_map, br_map in order:
        file0 = CAVE_LAYOUT[kind]["file"]
        va0 = APP_VA + file0
        global ADRP_TARGETS
        ADRP_TARGETS = adrp_map
        raw = assemble(asm)
        code, na, nb = patch_words(raw, va0, br_map)
        assert len(code) % 4 == 0
        assert na == len(adrp_map), (kind, na)
        assert file0 + len(code) <= CAVE_LAYOUT[kind]["max_end"], (kind, hex(file0 + len(code)))
        # stock 零区断言：cave 覆盖的 stock 字节必须全零
        span = img[file0:file0 + len(code)]
        assert not any(span), (kind, "cave span 非 stock 零", hex(file0))
        aud = audit_cave(kind, code, va0)
        caves[kind] = dict(file=file0, va=va0, pa=APP_PA + file0,
                           va_hex="0x1_%X" % va0, pa_hex="0x4_%X" % (APP_PA + file0),
                           len=len(code), insn=aud["insn"],
                           sha256=hashlib.sha256(code).hexdigest(),
                           stock_zero_span=[hex(file0), hex(file0 + len(code))],
                           crosses_0x2000=file0 < 0x2000 < file0 + len(code))
        audits[kind] = aud
        cave_bins[kind] = code
        print("  cave_%s file %#06X..%#06X VA %#011X len %3dB/%2d insn  adrp %s  tail -> %s"
              % (kind, file0, file0 + len(code), va0, len(code), aud["insn"],
                 [hex(int(p, 16)) for p in aud["adrp_pages"]], aud["tail_b"]))
    assert caves["d"]["file"] + caves["d"]["len"] <= caves["e"]["file"]
    total_cave = sum(c["len"] for c in caves.values())
    print("  两 cave 合计 %dB（stock 零区 0x1B78..0x3000）OK" % total_cave)

    # ---- 2) hook 新字节（b cave） ----
    print("\n=== 2) hook 新字（b cave）===")
    for kind, h in HOOKS.items():
        assert h["cave_key"] == kind
        cva = caves[kind]["va"]
        nw = enc_b(h["site_va"], cva)
        assert dec_b_target(h["site_va"], nw) == cva
        h["new_word"] = nw
        h["new_le"] = nw.to_bytes(4, "little").hex()
        h["new_asm"] = "b #%#x" % cva
        h["target_va"] = cva
        print("  %-2s %#08X -> %#08X  %s -> %s" % (kind, h["site_va"], cva,
                                                    h["orig_le"], h["new_le"]))

    # ---- 3) staging 计划（4 desc：cave_d, hook_d, cave_e, hook_e） ----
    print("\n=== 3) staging 计划（4 desc）===")
    descs, newbuf = [], bytearray()
    for kind in ("d", "e"):
        c = caves[kind]
        descs.append(dict(i=len(descs), src="cave_%s.bin" % kind, kind=kind,
                          dst_pa=c["pa"], dst_va=c["va"], file=c["file"], len=c["len"],
                          src_off=len(newbuf),
                          new="cave_%s.bin（本文件汇编，sha %s）" % (kind, c["sha256"][:12]),
                          exp=None, exp_rule="EXP=现场 live（staging 门禁：stock 全零或 == 本包）"))
        newbuf += cave_bins[kind]
        h = HOOKS[kind]
        descs.append(dict(i=len(descs), src="hook_%s" % kind, kind=kind,
                          dst_pa=h["site_pa"], dst_va=h["site_va"], file=h["file"], len=4,
                          src_off=len(newbuf),
                          new="b #%#x（本包）" % caves[kind]["va"],
                          exp=None, exp_rule="EXP=现场 live，门禁 ∈ {stock,本包 b}"))
        newbuf += struct.pack("<I", h["new_word"])
    NEW = bytes(newbuf)
    assert len(NEW) == total_cave + 8
    assert len(NEW) <= 0x400, "NEW %dB > 0x400" % len(NEW)
    desc_bytes = b"".join(struct.pack("<QII", d["dst_pa"], d["len"], d["src_off"])
                          for d in descs)
    for d in descs:
        print("  [%d] %-12s dst PA %#011X len %3d src_off %3d  %s"
              % (d["i"], d["src"], d["dst_pa"], d["len"], d["src_off"], d["new"]))
    print("  NEW=%dB NDESC=%d DESC=%s" % (len(NEW), len(descs), desc_bytes.hex()))

    # ---- 4) 洞字段表 ----
    fields = []
    def add(off, size, name, meaning):
        fields.append(dict(off=off, size=size, name=name, meaning=meaning))
    add(IDX["d_magic"], 4, "D_magic", "0xBDBD = 填充写者 memcpy 之后站点(0xD4BCD0) 执行过")
    add(IDX["d_count"], 4, "D_count", "hook D 命中次数（idx=count&7）")
    for i in range(8):
        add(IDX["d_x22"] + i * 8, 8, "D_x22[%d]" % i, "x22 = 本次 memcpy 的目标记录 = 池基+idx*0x22B8")
    for i in range(8):
        add(IDX["d_glob"] + i * 8, 8, "D_pool_global[%d]" % i,
            "u64[VA 0x1_1D7820F8] 池全局指针（写者 0xD4BCB4 同一字）")
    for i in range(8):
        add(IDX["d_u0"] + i * 4, 4, "D_u32_x22[%d]" % i, "u32[x22]（记录头）")
    for i in range(8):
        add(IDX["d_u4"] + i * 4, 4, "D_u32_x22p4[%d]" % i, "u32[x22+4]")
    for i in range(8):
        add(IDX["d_u1c68"] + i * 4, 4, "D_u32_1C68[%d]" % i, "u32[x22+0x1C68]（memcpy 目标首字）")
    for i in range(8):
        add(IDX["d_u1c6c"] + i * 4, 4, "D_u32_1C6C[%d]" % i,
            "u32[x22+0x1C6C] = u32[msg+4]（★填充门：已填 ⇒ 非 0）")
    add(IDX["e_magic"], 4, "E_magic", "0xBEBE = Begin memset 之前站点(0xD3B514) 执行过")
    add(IDX["e_count"], 4, "E_count", "hook E 命中次数（idx=count&7）")
    for i in range(8):
        add(IDX["e_x23"] + i * 8, 8, "E_x23[%d]" % i, "x23 = Begin 的 record 指针")
    for i in range(8):
        add(IDX["e_gate"] + i * 4, 4, "E_gate_1C6C[%d]" % i,
            "u32[x23+0x1C6C]（★memset 前门值：非 0 ⇒ 被填充写过、随后 memset 清掉）")
    for i in range(8):
        add(IDX["e_c98"] + i * 4, 4, "E_u32_C98[%d]" % i, "u32[x23+0xC98]（pas[0] 交叉核对）")

    # ---- 5) 判读元数据 ----
    judge_meta = dict(
        hole=dict(begin=hex(IDX["hole_begin"]), end=hex(IDX["hole_end"]),
                  read_len=IDX["hole_end"] - IDX["hole_begin"]),
        fill_chain=dict(
            writer="file 0xD4BB90 内 0xD4BCAC..0xD4BCCC：x22=[0x1D7820F8]+idx*0x22B8; "
                   "memcpy(x22+0x1C68,msg=x19,0x120)；hook D 站点在 memcpy 之后",
            msg4_note="memcpy 后 u32[x22+0x1C6C]=u32[msg+4]；v5.6 实测 msg+4=0x204502.. 非 0",
            begin="file 0xD3B080 内 0xD3B514：memset(record=x23,0,0x22B8) 之前；"
                  "随后 0xD3B528 memcpy(record,plan,0xD20B) 只覆盖 +0..0xD1F",
            end_pool="End 消费 cmd2 池记录 0x1_17B74398+n*0x22B8（5 槽）；"
                     "v5.5 采样这些记录 +0x1C6C=0"),
        pool=dict(base_hex=hex(CMD2_POOL["base"]), step=CMD2_POOL["step"],
                  slots=CMD2_POOL["slots"],
                  win=[hex(CMD2_POOL["win"][0]), hex(CMD2_POOL["win"][1])]),
        labels=["FILL_NOT_RUN", "POOL_MATCH", "POOL_DIFFER",
                "WIPE_BY_MEMSET", "NOT_WIPE",
                "FILL_WRITTEN_THEN_WIPED", "FILL_WRITTEN_NOT_WIPED",
                "FILL_DEST_DIFFER_POOL"],
        decision_order=[
            "D magic/count 无效 ⇒ FILL_NOT_RUN（写者未执行/未录制）",
            "D 有样本：x22 ∈ cmd2 池窗口[0x1_17B74000,0x1_17B80000) 任一 ⇒ POOL_MATCH，否则 POOL_DIFFER",
            "E 有样本：u32[x23+0x1C6C] 任一非 0 ⇒ WIPE_BY_MEMSET（填充先写、Begin memset 后清）",
            "POOL_MATCH + WIPE_BY_MEMSET ⇒ FILL_WRITTEN_THEN_WIPED（★时序解释：填充先于 Begin）",
            "POOL_MATCH + NOT_WIPE ⇒ FILL_WRITTEN_NOT_WIPED（同池但 Begin 现场未见，查 End 记录身份/时序）",
            "POOL_DIFFER ⇒ FILL_DEST_DIFFER_POOL（填充写别的池 ⇒ End 记录永远 0）",
        ],
        static_notes=[
            "写者 x22 = u64[0x1_1D7820F8] + w1*0x22B8；cave_d 同时采 x22 与全局指针，"
            "read 可反推 w1=(x22-global)/0x22B8 是否整除，判定池归属。",
            "Begin 先 memset(record,0,0x22B8) 再 memcpy(record,plan,0xD20B)；"
            "+0x1C68/+0x1C6C 在 0xD20 之外 ⇒ 只能由填充写者写；若 Begin 现场（memset 前）"
            "门值非 0，则填充曾写过同一 record，随后被 memset 清掉 ⇒ End 看到 0。",
            "hook E 对每个 Begin 调用都命中（5 槽 cmd2 + 其他 cmd），read 按 x23 池归属分组。",
            "范围守卫 [0x1_0F000000,0x1_40000000)：边界 2^24 对齐，用 "
            "lsr#24/sub#0x10F/cmp#0x31/b.hs 精确判定（与 v5.5 同语义）。",
        ],
    )

    # ---- 6) 写产物 ----
    print("\n=== 6) 写产物 ===")
    for kind, code in cave_bins.items():
        (HERE / ("cave_%s.bin" % kind)).write_bytes(code)
        print("  cave_%s.bin %dB sha %s" % (kind, len(code),
                                            hashlib.sha256(code).hexdigest()[:16]))

    meta = dict(
        version="v5.7",
        name="填充目标/时序探针（memcpy 后目标池归属 + Begin memset 前门值）",
        generated_by="work/s9port/probe/v57/build_v57.py",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va_base="0x1_1CA36000", pa_base="0x4_1CA36000",
                 file_rule="file = VA - 0x1_1CA36000"),
        hole=dict(va="0x1_1A000000", pa="0x4_1A000000",
                  write_range=[IDX["hole_begin"], IDX["hole_end"]],
                  fields=fields),
        caves=caves,
        hooks={k: {kk: vv for kk, vv in v.items() if kk not in ("orig_expect",)}
               for k, v in HOOKS.items()},
        hook_context={k: [dict(file=f, word="0x%08X" % w, note=n) for f, w, n in v]
                      for k, v in HOOK_CTX.items()},
        audit=audits,
        cave_layout=dict(
            area="file 0x1F80..0x20C0（stock 零区 0x1B78..0x3000 内）",
            stock_zero_run=["0x1B78", "0x3000"],
            veneer_table=["0x19BC", "0x1B78"],
            avoids=dict(v54=["0x1DC0", "0x1E84"], v55=["0x1E90", "0x1F6C"],
                        v56=["0x1B80", "0x1C40", "0x1CE0"]),
            task_note=("任务行文：cave 放 file 0x1F80（≤0x80B）与 0x2000（≤0x80B）。"
                       "实测 cave_d 在保留全部规定采样字段+守卫+重放后最短 37 条=148B=0x94>0x80B，"
                       "无法放入 0x1F80..0x2000；故 cave_d 仍起始 0x1F80（跨 0x2000 到 0x2014），"
                       "cave_e 顺延到 0x2040（64B 对齐、独立 cache line）。全段 stock 零已断言。"),
            crosses_0x2000=dict(d=True, e=False),
            total_len=total_cave,
        ),
        stage=dict(descs=descs, ndesc=len(descs), desc_bytes_hex=desc_bytes.hex(),
                   new_total=len(NEW), exp_total=len(NEW), limit="0x400", flags=1,
                   flags_note="代码补丁必须 MB_FLAGS=1（ic ialluis）",
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x1000)],
                   gate_rule=dict(
                       cave="live ∈ {stock 全零, 本包 cave_*.bin}（旧残留/脏值 ⇒ abort）",
                       hook="live ∈ {stock 原字, 本包 b 编码}",
                       exp_note="EXP = 现场 live 值（门禁校验通过后回填）；NEW = 本包字节"),
                   ),
        judge=judge_meta,
        evidence_refs=dict(
            v54="work/s9port/probe/v54/（Begin thunk 探针）",
            v55="work/s9port/probe/v55/（End record 探针：record+0x1C6C=0）",
            v56="work/s9port/probe/v56/（填充链探针：thunk 21 次/30s、msg+4 非 0）",
        ),
        sha256=dict(
            new=hashlib.sha256(NEW).hexdigest(),
            caves={k: hashlib.sha256(v).hexdigest() for k, v in cave_bins.items()},
            desc=hashlib.sha256(desc_bytes).hexdigest(),
        ),
    )
    (HERE / "build_v57.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print("  build_v57.json %d B" % (HERE / "build_v57.json").stat().st_size)
    print("\n=== 汇总 ===")
    print("  cave: %s" % ", ".join("%s %dB@file %#x" % (k, v["len"], v["file"])
                                  for k, v in caves.items()))
    print("  hook: %s" % ", ".join("%s file %#x %s->%s" % (k, v["file"], v["orig_le"],
                                                           v["new_le"])
                                  for k, v in HOOKS.items()))
    print("  NEW=%dB NDESC=%d 洞写 0x800..0x9FF  MB_FLAGS=1" % (len(NEW), len(descs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

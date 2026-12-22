#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v61.py -- v6.1「StatPas/CE + 事件链 + 发布链 + End 描述符」6 站点组合探针（纯离线）

问题：**E2 让 StatPas 走到 CE 配置点（executed 456 次）后，为什么 PAS 事件/PD 环仍无数据**。
做法：复用 v6.0 两个计数（H1/H2，同一 cave 区 file 0x2600，字节原样）+
      新增 4 个只读采样点（H3/H5/H6/H7，新区 file 0x2800..0x2E00）：
  H1 file 0xCEEE80  sub sp,sp,#0x600      StatPas 入口            magic 0xD1D1（v6.0 原样）
  H2 file 0xCF0380  mov w0,w25            per-strip CE 写 BL 前     magic 0xD2D2（v6.0 原样）
  H3 file 0x6312B0  adrp x1,#page         PAS 事件状态 setter 入口  magic 0xD3D3（PC 相对，重编码重放）
  H5 file 0x37DCD0  cbz x0,#0x...         PD 环 valid 唯一置 1 者   magic 0xD5D5（条件分支，语义重放）
  H6 file 0xD40758  mov x9,#0x1c68        End 描述符采样（x24=record） magic 0xD6D6
  H7 file 0xCF0570  bl 0xAD0D30           CE_STAT_PAS_TOP_Ctrl 下装   magic 0xD7D7（BL 重编码重放）

站点依据：work/s9port/open/{deep_ce_isp,deep_desc_format,deep_ring_format,deep_video_record_source}.md
纪律：analysis/538-结论审计-20261210.md（原始 dump/单变量/防 hook 冲突）。

merge 布局：desc[0]=cave_v60(file 0x2600, 288B, 与 v6.0 cave_merged.bin 逐字节相同)
            desc[1]=cave_new(file 0x2800, 4 段 H3/H5/H6/H7)
            desc[2..7]=6 个 4B hook；总 8 desc ≤8，NEW ≤0x400，MB_FLAGS=1。
洞：窗1 PA 0x4_1A000000..0x4_1A002000；H1 0x1000 / H2 0x1100 / H3 0x1200 /
    H5 0x1400 / H6 0x1500 / H7 0x1600（HM 读窗 0x1000..0x1700）。
约束：scratch 仅 x10-x17；H6 用 64B 栈帧保存全部被破坏寄存器 x10-x17（唯一允许栈）；
      magic/count 先落盘 → dc civac + dsb ish；deref 前范围检查（H6/H7：VA>>32==1）；
      重放站点原指令后 b 原 next；PC 相对原指令按语义从 cave 地址重编码。

运行：.venv-mac/bin/python work/s9port/probe/v61/build_v61.py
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
V60 = ROOT / "work" / "s9port" / "probe" / "v60"

# ---------------- 地址常量（file = VA - APP_VA；PA = VA + 0x3_00000000） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_V60_FILE = 0x2600                 # v6.0 cave 区（stock 全零；沿用）
CAVE_NEW_FILE = 0x2800                 # 新区（stock 全零，需断言）
CAVE_NEW_LIMIT = 0x600                 # 0x2800..0x2E00
CAVE_ZONE = (0x2600, 0x2E00)           # 两段 cave 合计必须落在 stock 全零区
NEW_LIMIT = 0x400
DESC_LIMIT = 8
HIST_CAVES = {"v5.8": (0x2100, 0x2350), "v5.9": (0x2400, 0x254C)}  # 避开历史 cave

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)

# ---- 6 个站点（file / 原字 / next / 语义） ----
H1_FILE, H1_STOCK = 0xCEEE80, 0xD11803FF          # sub sp,sp,#0x600
H2_FILE, H2_STOCK = 0xCF0380, 0x2A1903E0          # mov w0,w25
H3_FILE, H3_STOCK = 0x6312B0, 0x90000001          # adrp x1, #page(0x1_1D067000)
H5_FILE, H5_STOCK = 0x37DCD0, 0xB4000A20          # cbz x0, 0x1_1CDB3E14
H6_FILE, H6_STOCK = 0xD40758, 0xD2838D09          # mov x9, #0x1c68
H7_FILE, H7_STOCK = 0xCF0570, 0x97F781F0          # bl 0x1_1D506D30 (AD0D30)
H7_TARGET_FILE = 0xAD0D30                          # CE_STAT_PAS_TOP_Ctrl 下装器
SITES = [("H1", H1_FILE, H1_STOCK), ("H2", H2_FILE, H2_STOCK), ("H3", H3_FILE, H3_STOCK),
         ("H5", H5_FILE, H5_STOCK), ("H6", H6_FILE, H6_STOCK), ("H7", H7_FILE, H7_STOCK)]

# ---- 洞字段布局（相对洞基址；先 ++ 再 idx=count&7，槽 s=k&7） ----
H1D = dict(magic=0x1000, count=0x1004, idx=0x1008, x0=0x1040, x1=0x1080, x30=0x10C0)
H2D = dict(magic=0x1100, count=0x1104, idx=0x1108, x30=0x1140, x8=0x1180, x20=0x11C0)
H3D = dict(magic=0x1200, count=0x1204, idx=0x1208,
           x0=0x1240, x1=0x1280, x2=0x12C0, x3=0x1300, x30=0x1340)
H5D = dict(magic=0x1400, count=0x1404, idx=0x1408, x30=0x1440, x0=0x1480)
H6D = dict(magic=0x1500, count=0x1504, idx=0x1508, x24=0x1510,
           f1c68=0x1550, f1c6c=0x1570, fc98=0x1590, fca4=0x15B0)   # 后 4 组均为 8×u32
H7D = dict(magic=0x1600, count=0x1604, idx=0x1608, x30=0x1640, x1=0x1680,
           pd_pixel=0x16C0, mode=0x16C4, pgain=0x16C8, int_cand=0x16CC, plus10=0x16D0)
HOLES = dict(H1=H1D, H2=H2D, H3=H3D, H5=H5D, H6=H6D, H7=H7D)
MAGIC = dict(H1=0xD1D1, H2=0xD2D2, H3=0xD3D3, H5=0xD5D5, H6=0xD6D6, H7=0xD7D7)
IDX_MASK = 7
READ_BEGIN, READ_END = 0x1000, 0x1700

# ---------------- 站点上下文（构建断言，防镜像漂移；◆ 镜像逐字反汇编） ----------------
CTX = {
 "H1": [(0xCEEE80, 0xD11803FF, "sub sp,sp,#0x600   <- H1 StatPas 入口"),
        (0xCEEE84, 0xA90353F3, "stp x19,x20,[sp,#0x30] <- 原 next"),
        (0xCEEE98, 0xF90043FE, "str x30,[sp,#0x80]")],
 "H2": [(0xCF037C, 0x910D03E1, "add x1,sp,#0x340   <- 两分支汇合"),
        (0xCF0380, 0x2A1903E0, "mov w0,w25 <- H2 站点（BL AD2660 前一条）"),
        (0xCF0384, 0x97F788B7, "bl AD2660 <- 原 next（CE 配置写）")],
 "H3": [(0x6312B0, 0x90000001, "adrp x1,#0x1_1D067000 <- H3 站点（PC 相对：重编码）"),
        (0x6312B4, 0xF941B822, "ldr x2,[x1,#0x370] <- 原 next"),
        (0x6312B8, 0x79400041, "ldrh w1,[x2]"),
        (0x6312BC, 0x7100043F, "cmp w1,#1"),
        (0x6312C0, 0x540002A0, "b.eq 0x631314"),
        (0x631304, 0xB9000020, "str w0,[x1] <- setter 写点；x0=状态值"),
        (0x631330, 0xB9000040, "str w0,[x2] <- setter 第二写点")],
 "H5": [(0x37DCD0, 0xB4000A20, "cbz x0,0x1_1CDB3E14 <- H5 站点（条件分支：语义重放）"),
        (0x37DCD4, 0x90000007, "adrp x7,#0x1_1CDB3000 <- 原 next"),
        (0x37DCDC, 0xB940AC06, "ldr w6,[x0,#0xac]"),
        (0x37DD24, 0xF9400FF6, "ldr x22,[sp,#0x18]（16 槽不匹配 ret 路径）"),
        (0x37DDF4, 0x52800020, "mov w0,#1（valid=1 最后一步）"),
        (0x37DDF8, 0x39000280, "strb w0,[x20]（全镜像唯一写 valid=1）")],
 "H6": [(0xD40740, 0xD2827888, "mov x8,#0x13c4（同型上游块）"),
        (0xD40748, 0xB953CB02, "ldr w2,[x24,#0x13c8]"),
        (0xD4074C, 0x7100005F, "cmp w2,#0"),
        (0xD40758, 0xD2838D09, "mov x9,#0x1c68 <- H6 站点；x24=record"),
        (0xD4075C, 0x8B090300, "add x0,x24,x9 <- 原 next"),
        (0xD40760, 0xB95C6F02, "ldr w2,[x24,#0x1c6c]（NULL 门）"),
        (0xD4076C, 0xF9004820, "str x0,[x1,#0x90]（param+0x90=record+0x1C68）")],
 "H7": [(0xCF0504, 0xB9020FE0, "str w0,[sp,#0x20c]  pastop+0x00 pd_pixel=1"),
        (0xCF051C, 0x910833E1, "add x1,sp,#0x20c <- x1=&pastop_ctrl（站点入参）"),
        (0xCF0528, 0xB90213FA, "str w26,[sp,#0x210] pastop+0x04 mode=1"),
        (0xCF052C, 0xB90217E0, "str w0,[sp,#0x214]  pastop+0x08 pgain_mode"),
        (0xCF0560, 0x390863E0, "strb w0,[sp,#0x218] pastop+0x0C（byte 2/0）"),
        (0xCF0568, 0xB9021FE0, "str w0,[sp,#0x21c]  pastop+0x10 int_mode=2"),
        (0xCF056C, 0x2A1B03E0, "mov w0,w27"),
        (0xCF0570, 0x97F781F0, "bl 0x1_1D506D30 <- H7 站点（CE_STAT_PAS_TOP_Ctrl）"),
        (0xCF0574, 0x2A1A03E1, "mov w1,w26 <- 原 next"),
        (0xCF057C, 0x97F78925, "bl 0x1_1D508A10")],
}
# PC 相对原指令的语义重编码依据（构建期用 capstone 复核）
PCREL = {
 "H3": dict(kind="adrp", rd=1, target_page=0x1_1D067000,
            why="adrp 的页面 = 站点 PC 页；在 cave 内重放必须按 cave PC 重编码同 target page"),
 "H5": dict(kind="cbz", target=0x1_1CDB3E14,
            why="cbz 目标距 cave 3.6MB > ±1MB（imm19<<2）⇒ 不直接重编码，改为"
                "（cbnz x0,next 本地；b target；b next）等价语义"),
 "H7": dict(kind="bl", target=0x1_1D506D30,
            why="bl 目标距 cave 11.3MB < ±128MB ⇒ 按 cave PC 重编码 bl；返回后 x30 恢复为"
                "站点原 next VA（stock 语义：bl 后 x30=site+4），再 b next"),
}

# ---------------- 洞写入窗口（每站点） ----------------
WIN = dict(H1=(0x1000, 0x1100), H2=(0x1100, 0x1200), H3=(0x1200, 0x1400),
           H5=(0x1400, 0x1500), H6=(0x1500, 0x1600), H7=(0x1600, 0x1700))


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


def enc_bl(pc, target):
    assert pc & 3 == 0 and target & 3 == 0
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x94000000 | (imm & 0x03FFFFFF)


def dec_b_target(pc, word):
    assert (word & 0xFC000000) in (0x14000000, 0x94000000), hex(word)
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


# ---------------------------------------------------------------- cave 汇编
ASM_V60_H1 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010
    movz    w11, #0xD1D1
    str     w11, [x16, #0x1000]
    ldr     w11, [x16, #0x1004]
    add     w11, w11, #1
    str     w11, [x16, #0x1004]
    and     w12, w11, #7
    str     w12, [x16, #0x1008]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x40
    add     x13, x13, x12, lsl #3
    str     x0, [x13]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x80
    add     x13, x13, x12, lsl #3
    str     x1, [x13]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0xC0
    add     x13, x13, x12, lsl #3
    str     x30, [x13]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    dsb     ish
    sub     sp, sp, #0x600
    .word   0xBEEF0000
"""
ASM_V60_H2 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010
    movz    w11, #0xD2D2
    str     w11, [x16, #0x1100]
    ldr     w11, [x16, #0x1104]
    add     w11, w11, #1
    str     w11, [x16, #0x1104]
    and     w12, w11, #7
    str     w12, [x16, #0x1108]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x140
    add     x13, x13, x12, lsl #3
    str     x30, [x13]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x180
    add     x13, x13, x12, lsl #3
    str     x8, [x13]
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x1C0
    add     x13, x13, x12, lsl #3
    str     x20, [x13]
    add     x13, x16, #0x100
    add     x13, x13, #0x800
    add     x13, x13, #0x800
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    dsb     ish
    mov     w0, w25
    .word   0xBEEF0000
"""
ASM_H3 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010
    movz    w11, #0xD3D3
    str     w11, [x16, #0x1200]
    ldr     w11, [x16, #0x1204]
    add     w11, w11, #1
    str     w11, [x16, #0x1204]
    and     w12, w11, #7
    str     w12, [x16, #0x1208]
    add     x13, x16, x12, lsl #3
    str     x0, [x13, #0x1240]
    str     x1, [x13, #0x1280]
    str     x2, [x13, #0x12C0]
    str     x3, [x13, #0x1300]
    str     x30, [x13, #0x1340]
    add     x13, x16, #0x1000
    add     x13, x13, #0x200
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    dsb     ish
    .word   0xDEAD0001
    .word   0xBEEF0000
"""
ASM_H5 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010
    movz    w11, #0xD5D5
    str     w11, [x16, #0x1400]
    ldr     w11, [x16, #0x1404]
    add     w11, w11, #1
    str     w11, [x16, #0x1404]
    and     w12, w11, #7
    str     w12, [x16, #0x1408]
    add     x13, x16, x12, lsl #3
    str     x30, [x13, #0x1440]
    str     x0, [x13, #0x1480]
    add     x13, x16, #0x1000
    add     x13, x13, #0x400
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    dsb     ish
    cbnz    x0, 1f
    .word   0xB2FF0000
1:  .word   0xBEEF0000
"""
ASM_H6 = r"""
.text
.global _start
_start:
    stp     x10, x11, [sp, #-0x40]!
    stp     x12, x13, [sp, #0x10]
    stp     x14, x15, [sp, #0x20]
    stp     x16, x17, [sp, #0x30]
    .word   0xDEAD0010
    movz    w11, #0xD6D6
    str     w11, [x16, #0x1500]
    ldr     w11, [x16, #0x1504]
    add     w11, w11, #1
    str     w11, [x16, #0x1504]
    and     w12, w11, #7
    str     w12, [x16, #0x1508]
    add     x14, x16, x12, lsl #3
    str     x24, [x14, #0x1510]        /* 指针本身先落盘（非 deref；坏指针也采样） */
    lsr     x13, x24, #32
    cmp     x13, #1
    b.ne    2f
    mov     x10, x24
    add     x13, x16, x12, lsl #2
    ldr     w11, [x10, #0x1c68]
    str     w11, [x13, #0x1550]
    ldr     w11, [x10, #0x1c6c]
    str     w11, [x13, #0x1570]
    ldr     w11, [x10, #0xc98]
    str     w11, [x13, #0x1590]
    ldr     w11, [x10, #0xca4]
    str     w11, [x13, #0x15b0]
2:  add     x13, x16, #0x1000
    add     x13, x13, #0x500
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    dsb     ish
    ldp     x10, x11, [sp]
    ldp     x12, x13, [sp, #0x10]
    ldp     x14, x15, [sp, #0x20]
    ldp     x16, x17, [sp, #0x30]
    add     sp, sp, #0x40
    mov     x9, #0x1c68
    .word   0xBEEF0000
"""
ASM_H7 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010
    movz    w11, #0xD7D7
    str     w11, [x16, #0x1600]
    ldr     w11, [x16, #0x1604]
    add     w11, w11, #1
    str     w11, [x16, #0x1604]
    and     w12, w11, #7
    str     w12, [x16, #0x1608]
    add     x13, x16, x12, lsl #3
    str     x30, [x13, #0x1640]
    str     x1, [x13, #0x1680]
    lsr     x13, x1, #32
    cmp     x13, #1
    b.ne    3f
    ldr     w11, [x1, #0]
    str     w11, [x16, #0x16c0]
    ldr     w11, [x1, #4]
    str     w11, [x16, #0x16c4]
    ldr     w11, [x1, #8]
    str     w11, [x16, #0x16c8]
    ldr     w11, [x1, #0xc]
    str     w11, [x16, #0x16cc]
    ldr     w11, [x1, #0x10]
    str     w11, [x16, #0x16d0]
3:  add     x13, x16, #0x1000
    add     x13, x13, #0x600
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    add     x13, x13, #0x40
    dc      civac, x13
    dsb     ish
    .word   0xB1FF0000
    movz    x30, #0x6574
    movk    x30, #0x1D72, lsl #16
    movk    x30, #1, lsl #32
    .word   0xBEEF0000
"""

ADRP_HOLE = 0xDEAD0010
ADRP_H3 = 0xDEAD0001
BL_H7 = 0xB1FF0000
B_H5T = 0xB2FF0000
B_NEXT = 0xBEEF0000


def assemble(asm):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        s, o = td / "c.s", td / "c.o"
        s.write_text(asm)
        subprocess.run(["xcrun", "clang", "-target", "aarch64-none-elf", "-c",
                        "-o", str(o), str(s)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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


def patch_cave(code, base_va, next_va, hole_va, h3_page):
    """占位符 → 真实编码（PC 相对指令一律按 cave 内 PC 重编码）。"""
    out = bytearray(code)
    seen = {ADRP_HOLE: 0, ADRP_H3: 0, BL_H7: 0, B_H5T: 0, B_NEXT: 0}
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if w == ADRP_HOLE:
            struct.pack_into("<I", out, i, enc_adrp(pc, hole_va, 16))
            seen[ADRP_HOLE] += 1
        elif w == ADRP_H3:
            struct.pack_into("<I", out, i, enc_adrp(pc, h3_page, 1))
            seen[ADRP_H3] += 1
        elif w == BL_H7:
            struct.pack_into("<I", out, i, enc_bl(pc, APP_VA + H7_TARGET_FILE))
            seen[BL_H7] += 1
        elif w == B_H5T:
            struct.pack_into("<I", out, i, enc_b(pc, PCREL["H5"]["target"]))
            seen[B_H5T] += 1
        elif w == B_NEXT:
            struct.pack_into("<I", out, i, enc_b(pc, next_va))
            seen[B_NEXT] += 1
    assert seen[ADRP_HOLE] == 1 and seen[B_NEXT] == 1, seen
    assert all(v <= 1 for v in seen.values()), seen
    return bytes(out)


# ---------------------------------------------------------------- 静态审计
def _cs():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    return md


def audit_cave(code, cave_va, tag, next_va, mem_allowed, adrp_expect,
               dc_min, dsb_min, allow_sp=None, allow_x30_write=False,
               replay_last2=None, max_insn=None):
    """静态审计：洞页 adrp / scratch 写面 / 无非法栈 / flush 顺序 / 尾重放+尾 b / 写面窗口。"""
    from capstone.arm64_const import ARM64_OP_MEM
    md = _cs()
    insns = list(md.disasm(code, cave_va))
    assert len(insns) * 4 == len(code), (tag, len(insns), len(code))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    if max_insn:
        assert len(insns) <= max_insn, (tag, len(insns))
    adrps, stores, loads, dcs, dsbs, branches = [], [], [], 0, 0, []
    mem_bases = set()
    sp_access = []
    for ins in insns:
        w = struct.unpack_from("<I", ins.bytes, 0)[0]
        if ins.mnemonic == "adrp":
            adrps.append((ins.address, dec_adrp_target(ins.address, w),
                          ins.op_str.split(",")[0].strip()))
        for o in ins.operands:
            if o.type == ARM64_OP_MEM and o.mem.base != 0:
                b = ins.reg_name(o.mem.base)
                mem_bases.add(b)
                if b == "sp":
                    sp_access.append((ins.address - cave_va, ins.mnemonic, o.mem.disp))
        if ins.mnemonic in ("str", "strb", "strh", "stp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    stores.append((ins.address - cave_va, ins.mnemonic,
                                   ins.reg_name(o.mem.base), o.mem.disp))
        if ins.mnemonic in ("ldr", "ldrb", "ldrh", "ldp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    loads.append((ins.address - cave_va, ins.mnemonic,
                                  ins.reg_name(o.mem.base), o.mem.disp))
        if ins.mnemonic == "dc":
            dcs += 1
        if ins.mnemonic == "dsb":
            dsbs += 1
        if ins.mnemonic in ("b", "bl", "cbnz", "cbz"):
            branches.append((ins.address, ins.mnemonic, ins.op_str))
    # 1) adrp
    got_adrp = sorted((hex(t), r) for _, t, r in adrps)
    exp_adrp = sorted((hex(t), ("x%d" % rd) if isinstance(rd, int) else rd)
                      for t, rd in adrp_expect)
    assert got_adrp == exp_adrp, (tag, got_adrp, exp_adrp)
    # 2) 内存基址白名单
    assert mem_bases <= set(mem_allowed), (tag, mem_bases)
    # 3) 栈：只允许 H6 的 4×stp + 4×ldp + add sp（平衡）
    if allow_sp:
        assert len(sp_access) == 8, (tag, sp_access)
        assert sum(1 for _, m, _ in sp_access if m == "stp") == 4
        assert sum(1 for _, m, _ in sp_access if m == "ldp") == 4
        assert not any(m == "str" or m == "ldr" for _, m, _ in sp_access)
    else:
        assert "sp" not in mem_bases, (tag, mem_bases)
    # 4) flush 顺序：dc 数 / dsb 数 / 第一个 dc 在最后一个 str 之后
    assert dcs >= dc_min, (tag, dcs)
    assert dsbs >= dsb_min, (tag, dsbs)
    dc_idx = next(k for k, t in enumerate(texts) if t.startswith("dc "))
    str_idx = max(k for k, t in enumerate(texts) if t.startswith(("str ", "stp ")))
    assert dc_idx > str_idx or tag.startswith("H6"), (tag, dc_idx, str_idx)
    # 5) magic/count 先落盘：movz w11,#magic → str magic → ldr count → add → str count → 采样
    import re as _re
    m = MAGIC[tag]
    mi = next(k for k, t in enumerate(texts) if _re.match(r"movz? w11, #0x", t))
    assert int(texts[mi].split("#")[1], 0) == m, (tag, texts[mi], hex(m))
    assert texts[mi + 1].startswith("str w11, [x16,") and \
        int(texts[mi + 1].split("#")[-1].rstrip("]"), 0) == HOLES[tag]["magic"], \
        (tag, texts[mi + 1])
    assert texts[mi + 2].startswith("ldr w11, [x16,") and texts[mi + 3].startswith("add w11"), \
        (tag, texts[mi + 2:mi + 4])
    cnt_idx = mi + 4
    assert texts[cnt_idx].startswith("str w11, [x16,"), (tag, texts[cnt_idx])
    arr_idx = next(k for k, t in enumerate(texts)
                   if t.startswith(("str x0, [x13", "str x1, [x13", "str x2, [x13",
                                   "str x3, [x13", "str x30, [x13", "str x24, [x14",
                                   "str x30, [x13", "str x0, [x13")))
    assert cnt_idx < arr_idx, (tag, cnt_idx, arr_idx)
    # 6) 写面窗口：x16 直接偏移与动态基址的常量偏移都必须在 WIN[tag]
    lo, hi = WIN[tag]
    min_off = min(d for _, _, b, d in stores) - 0x40
    for off, mn, base, disp in stores:
        if base == "x16":
            assert lo <= disp < hi, (tag, hex(disp), hex(lo), hex(hi))
        elif base in ("x13", "x14"):
            # 基址 = x16 + idx*k（idx≤7）⇒ 绝对偏移 = disp + idx*k ≤ disp+0x38
            assert lo <= disp and disp + 0x40 <= hi, (tag, hex(disp), hex(lo), hex(hi))
    # 7) 尾 b 目标 = next
    assert insns[-1].mnemonic == "b", (tag, insns[-1].mnemonic)
    tail = dec_b_target(insns[-1].address,
                        struct.unpack_from("<I", code, len(code) - 4)[0])
    assert tail == next_va, (tag, hex(tail), hex(next_va))
    # 8) 重放原指令（尾 b 前）
    if replay_last2:
        got = struct.unpack_from("<I", code, len(code) - 8)[0]
        assert got == replay_last2, (tag, hex(got), hex(replay_last2))
    # 9) 不写 x19-x29/x30（H1 的 sub sp 重放 / H7 的 x30 恢复除外）
    from capstone import CS_AC_WRITE
    write_regs = set()
    for ins in insns:
        for o in ins.operands:
            if o.access & CS_AC_WRITE and o.type == 1:
                write_regs.add(ins.reg_name(o.reg))
    bad = {r for r in write_regs
           if r in ["x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26", "x27",
                    "x28", "x29"]}
    assert not bad, (tag, bad)
    if not allow_x30_write:
        assert "x30" not in write_regs, (tag, "x30")
    if allow_sp:
        # H6 必须出现 x10-x17 的保存/恢复（写面覆盖）
        assert {"x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17"} <= write_regs, \
            (tag, write_regs)
    return dict(insn=len(insns), code_len=len(code),
                adrp_pages=[hex(t) for _, t, _ in adrps],
                adrp_rd=[r for _, _, r in adrps],
                dc_civac=dcs, dsb=dsbs, tail_b=hex(next_va),
                mem_bases=sorted(mem_bases),
                store_offsets=[hex(d) for _, _, _, d in stores],
                load_bases=sorted({b for _, _, b, _ in loads}),
                text=texts)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 站点原字节断言（◆ 镜像） + 上下文 ----
    site_va = {}
    for tag, f, w in SITES:
        got = struct.unpack_from("<I", img, f)[0]
        assert got == w, "image drift %s @%#x: %#x != %#x" % (tag, f, got, w)
        site_va[tag] = APP_VA + f
        assert site_va[tag] & 3 == 0
    for tag, ctxs in CTX.items():
        for f, w, note in ctxs:
            got = struct.unpack_from("<I", img, f)[0]
            assert got == w, "ctx drift %s @%#x: %#x != %#x (%s)" % (tag, f, got, w, note)

    # ---- PC 相对原指令语义复核（capstone） ----
    md = _cs()
    from capstone.arm64_const import ARM64_OP_IMM
    prel = {}
    for tag, f, w in SITES:
        if tag not in PCREL:
            continue
        ins = next(md.disasm(img[f:f + 4], site_va[tag]))
        assert ins.mnemonic == PCREL[tag]["kind"], (tag, ins.mnemonic)
        if PCREL[tag]["kind"] == "adrp":
            rd = ins.reg_name(ins.operands[0].reg)
            tgt = ins.operands[1].imm
            assert rd == "x%d" % PCREL[tag]["rd"] and tgt == PCREL[tag]["target_page"], \
                (tag, rd, hex(tgt))
            assert dec_adrp_target(site_va[tag], w) == tgt
        else:
            tgt = ins.operands[-1].imm
            assert tgt == PCREL[tag]["target"], (tag, hex(tgt), hex(PCREL[tag]["target"]))
        prel[tag] = dict(kind=PCREL[tag]["kind"],
                         decoded_target=hex(PCREL[tag]["target_page"]
                                            if PCREL[tag]["kind"] == "adrp"
                                            else PCREL[tag]["target"]),
                         why=PCREL[tag]["why"])

    # ---- stock 零区断言（两段 cave） ----
    z0, z1 = CAVE_ZONE
    assert not any(img[z0:z1]), "cave 选址非 stock 全零"
    assert all(not (s < z1 and e > z0) for s, e in HIST_CAVES.values())

    # ---- 复用 v6.0 cave：重新汇编 + 与 v6.0 产物逐字节比对 ----
    v60_bin = (V60 / "cave_merged.bin").read_bytes()
    v60_meta = json.loads((V60 / "build_v60.json").read_text())
    assert hashlib.sha256(v60_bin).hexdigest() == v60_meta["caves"]["merged"]["sha256"]
    cv1_va = APP_VA + CAVE_V60_FILE
    c1 = patch_cave(assemble(ASM_V60_H1), cv1_va, site_va["H1"] + 4, HOLE["va"], 0)
    cv2_va = cv1_va + 0x90
    c2 = patch_cave(assemble(ASM_V60_H2), cv2_va, site_va["H2"] + 4, HOLE["va"], 0)
    cave_v60 = c1 + b"\0" * (0x90 - len(c1)) + c2
    assert cave_v60 == v60_bin, "v6.0 cave 复用不一致"
    assert len(cave_v60) == 288 == v60_meta["caves"]["merged"]["len"]

    # ---- 新 cave（H3/H5/H6/H7）----
    new_va = APP_VA + CAVE_NEW_FILE
    specs = [
        ("H3", ASM_H3, site_va["H3"] + 4, (HOLE["va"], 16), (PCREL["H3"]["target_page"], 1),
         6, True, None),
        ("H5", ASM_H5, site_va["H5"] + 4, (HOLE["va"], 16), None, 3, False, None),
        ("H6", ASM_H6, site_va["H6"] + 4, (HOLE["va"], 16), None, 4, False, H6_STOCK),
        ("H7", ASM_H7, site_va["H7"] + 4, (HOLE["va"], 16), None, 4, True, None),
    ]
    chunks, aud = {}, {}
    off = 0
    for tag, asm, nxt, adrp1, adrp2, dc_min, x30w, replay in specs:
        cave_va = new_va + off
        code = patch_cave(assemble(asm), cave_va, nxt, HOLE["va"],
                          PCREL["H3"]["target_page"] if tag == "H3" else 0)
        adrp_expect = [adrp1] + ([adrp2] if adrp2 else [])
        aud[tag] = audit_cave(
            code, cave_va, tag, nxt,
            mem_allowed=(["x16", "x13"] if tag in ("H3", "H5")
                         else ["x16", "x13", "x14", "x10", "sp"] if tag == "H6"
                         else ["x16", "x13", "x1"]),
            adrp_expect=adrp_expect, dc_min=dc_min, dsb_min=1,
            allow_sp=(tag == "H6"), allow_x30_write=x30w, replay_last2=replay)
        aud[tag]["va"] = hex(cave_va)
        aud[tag]["next_va"] = hex(nxt)
        chunks[tag] = dict(off=off, va=cave_va, code=code, next_va=nxt)
        off += len(code)
    cave_new = b"".join(chunks[t]["code"] for t in ("H3", "H5", "H6", "H7"))
    assert len(cave_new) == off <= CAVE_NEW_LIMIT, (len(cave_new), CAVE_NEW_LIMIT)

    # H5 条件分支语义审计：cbnz 本地 / b target / b next
    h5 = audit_cave(chunks["H5"]["code"], chunks["H5"]["va"], "H5", chunks["H5"]["next_va"],
                    ["x16", "x13"], [(HOLE["va"], 16)], 3, 1)
    ins5 = list(_cs().disasm(chunks["H5"]["code"], chunks["H5"]["va"]))
    assert ins5[-3].mnemonic == "cbnz" and "x0" in ins5[-3].op_str
    b_tgt = dec_b_target(ins5[-2].address,
                         struct.unpack_from("<I", chunks["H5"]["code"],
                                            len(chunks["H5"]["code"]) - 8)[0])
    assert b_tgt == PCREL["H5"]["target"], hex(b_tgt)
    assert ins5[-2].mnemonic == "b" and ins5[-1].mnemonic == "b"
    # H7 语义审计：bl 重编码 + x30 恢复 + 尾 b
    code7, va7 = chunks["H7"]["code"], chunks["H7"]["va"]
    ins7 = list(_cs().disasm(code7, va7))
    idx_bl = next(k for k, i in enumerate(ins7) if i.mnemonic == "bl")
    assert dec_b_target(ins7[idx_bl].address,
                        struct.unpack_from("<I", code7, idx_bl * 4)[0]) == APP_VA + H7_TARGET_FILE
    x30_words = [struct.unpack_from("<I", code7, (idx_bl + 1 + k) * 4)[0] for k in range(3)]
    assert (x30_words[0] & 0xFFE0001F) == 0xD280001E, hex(x30_words[0])      # movz x30
    assert (x30_words[1] & 0xFFE0001F) == 0xF2A0001E, hex(x30_words[1])      # movk x30,lsl16
    assert (x30_words[2] & 0xFFE0001F) == 0xF2C0001E, hex(x30_words[2])      # movk x30,lsl32
    val = (x30_words[0] >> 5 & 0xFFFF) | ((x30_words[1] >> 5 & 0xFFFF) << 16) | \
          ((x30_words[2] >> 5 & 0xFFFF) << 32)
    assert val == chunks["H7"]["next_va"], (hex(val), hex(chunks["H7"]["next_va"]))
    # H3 语义审计：重编码 adrp rd=x1 target page 与站点原指令一致
    code3, va3 = chunks["H3"]["code"], chunks["H3"]["va"]
    adrp3 = list(_cs().disasm(code3, va3))[-2]
    assert adrp3.mnemonic == "adrp" and adrp3.op_str.startswith("x1")
    assert dec_adrp_target(adrp3.address,
                           struct.unpack_from("<I", code3, len(code3) - 8)[0]) == \
        PCREL["H3"]["target_page"]
    assert chunks["H3"]["code"][-8:-4] != struct.pack("<I", H3_STOCK)  # PC 变 ⇒ 字面必须变
    assert enc_adrp(site_va["H3"], PCREL["H3"]["target_page"], 1) == H3_STOCK

    # ---- hook 新字（b cave）----
    hooks = {}
    hook_target = dict(H1=(cv1_va, 0), H2=(cv2_va, 0), H3=(chunks["H3"]["va"], 0),
                       H5=(chunks["H5"]["va"], 0), H6=(chunks["H6"]["va"], 0),
                       H7=(chunks["H7"]["va"], 0))
    for tag, f, w in SITES:
        tgt = hook_target[tag][0]
        new = enc_b(site_va[tag], tgt)
        assert dec_b_target(site_va[tag], new) == tgt
        hooks[tag] = dict(file=f, site_va=site_va[tag], site_pa=APP_PA + f, stock=w,
                          new=new, target=tgt, next_file=f + 4,
                          next_word=struct.unpack_from("<I", img, f + 4)[0])
        assert new != w

    # ---- 落盘：cave / desc / NEW ----
    (HERE / "cave_v60.bin").write_bytes(cave_v60)
    (HERE / "cave_new.bin").write_bytes(cave_new)
    NEW = cave_v60 + cave_new
    descs = [
        dict(i=0, name="cave_v60", kind="cave_v60", file=CAVE_V60_FILE, va=cv1_va,
             pa=APP_PA + CAVE_V60_FILE, len=len(cave_v60), src_off=0, stock_zero=True,
             gate="live ∈ {stock 全零, v6.0 cave_merged.bin, 本包}",
             note="v6.0 cave 原样：cave1 H1@0 + cave2 H2@0x90（H3/H5/H6/H7 的 hole 区不重叠）"),
        dict(i=1, name="cave_new", kind="cave_new", file=CAVE_NEW_FILE, va=new_va,
             pa=APP_PA + CAVE_NEW_FILE, len=len(cave_new), src_off=len(cave_v60),
             stock_zero=True, gate="live ∈ {stock 全零, 本包}",
             note="H3@0/H5@%d/H6@%d/H7@%d" % (chunks["H5"]["off"], chunks["H6"]["off"],
                                              chunks["H7"]["off"])),
    ]
    order = ["H1", "H2", "H3", "H5", "H6", "H7"]
    for k, tag in enumerate(order):
        h = hooks[tag]
        descs.append(dict(i=2 + k, name="hook_" + tag.lower(), kind="hook_" + tag.lower(),
                          file=h["file"], va=h["site_va"], pa=h["site_pa"], len=4,
                          src_off=len(cave_v60) + len(cave_new) + 4 * k, stock_zero=False,
                          gate="live ∈ {stock %s, 本包 b}" % h["stock"].to_bytes(4, "little").hex(),
                          note="file %#x → b cave_%s" % (h["file"], tag)))
        NEW += h["new"].to_bytes(4, "little")
    assert [d["src_off"] for d in descs] == [0, len(cave_v60)] + \
        [len(cave_v60) + len(cave_new) + 4 * k for k in range(6)]
    assert len(NEW) <= NEW_LIMIT and len(descs) <= DESC_LIMIT, (len(NEW), len(descs))
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    (HERE / "payload_desc.bin").write_bytes(DESC)
    (HERE / "payload_new.bin").write_bytes(NEW)

    # ---- json ----
    hook_json = {}
    for tag in order:
        h = hooks[tag]
        ctxs = [dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX[tag]]
        entry = dict(name=tag, file=h["file"], site_va=hex(h["site_va"]),
                     site_pa=hex(h["site_pa"]), orig_word=hex(h["stock"]),
                     orig_le=h["stock"].to_bytes(4, "little").hex(),
                     new_word=hex(h["new"]), new_le=h["new"].to_bytes(4, "little").hex(),
                     new_asm="b #%#x" % h["target"], target_va=hex(h["target"]),
                     next_file=h["next_file"], next_va=hex(site_va[tag] + 4),
                     next_word=hex(h["next_word"]), magic=hex(MAGIC[tag]),
                     hole=hex(WIN[tag][0]), sample=[k for k in HOLES[tag] if k not in
                                                    ("magic", "count", "idx")],
                     context=ctxs,
                     replay_mode="cave 末尾重放原指令后 b 原 next",
                     pcrel=prel.get(tag))
        if tag == "H7":
            entry["sample_fields"] = dict(
                x1="&pastop_ctrl（站点前 0xCF051C add x1,sp,#0x20c；x1+0/+4/+8/+0xC/+0x10）",
                note="任务指定采 +0/+4/+8/+0xC；指令显示 int_mode=2 实际写在 +0x10"
                     "（0xCF0568 str w0,[sp,#0x21c]），+0xC 是 byte 2/0（0xCF0560），"
                     "故额外采 +0x10（共 5 个 u32），避免误判")
        hook_json[tag] = entry
    meta = dict(
        version="v6.1",
        name="StatPas/CE + 事件链 + 发布链 + End 描述符 6 站点组合探针",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/未碰 USB/未跑 gate",
        question="E2 让 StatPas 走到 CE 配置点（executed 456 次）后，为什么 PAS 事件/PD 环仍无数据",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - APP_VA；PA = VA + 0x3_00000000"),
        caves=dict(
            v60=dict(file=CAVE_V60_FILE, va=hex(cv1_va), pa=hex(APP_PA + CAVE_V60_FILE),
                     len=len(cave_v60), sha256=hashlib.sha256(cave_v60).hexdigest(),
                     source="work/s9port/probe/v60/cave_merged.bin（逐字节复用）",
                     stock_zero_span=[hex(CAVE_V60_FILE), hex(CAVE_NEW_FILE)],
                     split=dict(H1=dict(va=hex(cv1_va), off=0, len=len(c1)),
                                H2=dict(va=hex(cv2_va), off=0x90, len=len(c2)))),
            new=dict(file=CAVE_NEW_FILE, va=hex(new_va), pa=hex(APP_PA + CAVE_NEW_FILE),
                     len=len(cave_new), limit=hex(CAVE_NEW_LIMIT),
                     sha256=hashlib.sha256(cave_new).hexdigest(),
                     stock_zero_span=[hex(CAVE_NEW_FILE), hex(0x2E00)],
                     split={t: dict(off=chunks[t]["off"], va=hex(chunks[t]["va"]),
                                    len=len(chunks[t]["code"])) for t in ("H3", "H5", "H6", "H7")}),
        ),
        hooks=hook_json,
        hole=dict(va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
                  read_range=[READ_BEGIN, READ_END],
                  layout=[dict(off=hex(HOLES[t][k]), size=("64" if t in ("H1", "H2", "H3", "H5")
                                                           else "64" if k == "x24" else "32"),
                               writer="cave_" + t.lower(),
                               field=("magic=" + hex(MAGIC[t])) if k == "magic" else
                                     ("count++" if k == "count" else
                                      ("idx=count&7" if k == "idx" else k)))
                          for t in ("H1", "H2", "H3", "H5", "H6", "H7")
                          for k in HOLES[t]]),
        pcrel_basis=prel,
        audit={t: aud[t] for t in ("H3", "H5", "H6", "H7")},
        v60_reuse=dict(sha256=hashlib.sha256(cave_v60).hexdigest(),
                       v60_source_sha256=v60_meta["caves"]["merged"]["sha256"],
                       identical=True),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x2000)],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="cave∈{零/v6.0 旧/本包}；hook∈{stock/本包 b/v6.0 旧 b}；"
                             "EXP=live；回读 NEW/EXP/DESC 一致后 ARM"),
        judge=dict(
            labels=["STATPAS_CALLED", "CE_RAN", "EVENT_SETTER_CALLED", "PUBLISH_RAN",
                    "PASTOP_DOWNLOAD_RAN", "END_GATE"],
            end_gate=dict(f1c68="u32[record+0x1C68]（param+0x90 指向的 PAS 描述符地址）",
                          f1c6c="u32[record+0x1C6C]（NULL 门：非 0 才把 +0x1C68 写进 param+0x90）",
                          fc98="u32[record+0xC98]（begin_in pas[0].output_enable）",
                          fca4="u32[record+0xCA4]（begin_in pas[1].output_enable）"),
            note="H5=PD 环 valid 唯一置 1 者；H7=CE_STAT_PAS_TOP_Ctrl 下装（pd_pixel=+0/mode=+4/"
                 "pgain=+8/int_mode=+0x10）；H3=PAS 事件状态 setter；H6=End 描述符打包前现场"),
    )
    (HERE / "build_v61.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("=== v6.1 build OK ===")
    print("  app sha256 %s… (asserted)" % sha[:16])
    print("  cave_v60 file %#06x len %dB sha %s…（== v6.0）"
          % (CAVE_V60_FILE, len(cave_v60), hashlib.sha256(cave_v60).hexdigest()[:16]))
    print("  cave_new file %#06x len %dB sha %s…  H3@%d H5@%d H6@%d H7@%d"
          % (CAVE_NEW_FILE, len(cave_new), hashlib.sha256(cave_new).hexdigest()[:16],
             chunks["H3"]["off"], chunks["H5"]["off"], chunks["H6"]["off"], chunks["H7"]["off"]))
    for tag in order:
        h = hooks[tag]
        print("  hook %-2s file %#08x: %s -> %s (b -> %#x)"
              % (tag, h["file"], h["stock"].to_bytes(4, "little").hex(),
                 h["new"].to_bytes(4, "little").hex(), h["target"]))
    print("  NEW=%dB descs=%d NEW sha=%s" % (len(NEW), len(descs),
                                             hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    print("  WIN1 洞 %#x + %#x..%#x / MB_FLAGS=1" % (HOLE["pa"], READ_BEGIN, READ_END))


if __name__ == "__main__":
    main()

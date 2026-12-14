#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v58.py -- v5.8「fill 函数前段门探针」构建（纯离线；不连相机/不碰 USB）

目标（◆ 静态 + v5.6/v5.7 实测）：填充写者 fill 函数 file 0xD4BB90 在 60p 录制中由
thunk 调用（v5.6：file 0x8CB1B0 `b 0xD4BB90` 命中 21 次/30s），但 v5.7 在 file 0xD4BCD0
（描述符 memcpy 之后）的 D hook 实测 **count=0** ⇒ 函数在到 memcpy 之前就提前返回。
本包在 fill 函数前段 5 个站点只读采样，定位是哪道门提前返回：

  P1 file 0xD4BBC0 `cmp x21,#0`        —— 前段入口（x19=msg/x20/x21 三参存活）
  P2 file 0xD4BBE4 `ldr w5,[x19,#4]`   —— msg+4 现场（cbz w5 门之前）
  P3 file 0xD4BC7C `ldr w0,[x19,#4]`   —— 类型分派前（ubfx type/idx 之前）
  P4 file 0xD4BD00 `adrp x19,#0x11d782000` —— 早退路径 A（0xD4BD00.. ret w0=4）
  P5 file 0xD4BD80 `adrp x20,#0x11d782000` —— 早退路径 B（0xD4BD80.. ret w0=2）

写者实现（◆ 本包构建时逐字断言自 work/compress_pr_app.bin；file = VA-0x1_1CA36000）：
  file 0xD4BB90: stp x19,x20,[sp,#-0x50]!; mov x19,x0(msg); mov x20,x2; str x21; str x30;
                 mov x21,x1; bl 0x11D829A40; tst w0,#0xff; b.eq 0xD4BD6C(→ret 1)
  0xD4BBB4 stp x22,x23,[sp,#0x18]; adrp x22,0x1_1D782000; ldr x23,[x22,#0x78]
  0xD4BBC0 cmp x21,#0; ccmp x20,#0; ccmp x19,#0     ← P1 站点
  0xD4BBCC ldr x0,[x23]; ldrh w0,[x0]; and w0,w0,#0x1000
  0xD4BBD8 b.eq 0xD4BD00                           → P4 路径（w0=0：bit12 清）
  0xD4BBDC ldr x1,[x20,#8]; cbz x1,0xD4BD00        → P4 路径（w0=0x1000：x1=0）
  0xD4BBE4 ldr w5,[x19,#4]                          ← P2 站点
  0xD4BBE8 cbz w5,0xD4BD80                          → P5 路径（msg+4==0）
  0xD4BBEC ldr w1,[x19,#0xc]; cbnz w1,0xD4BC04
  0xD4BBF4 ldr x2,[x19,#0x28]; ldr x1,[x19,#0x40]; cmp; b.ne 0xD4BE10
  0xD4BC70 mov w1,#0; mov x0,x19; bl 0x11D761E50    （中段）
  0xD4BC7C ldr w0,[x19,#4]                          ← P3 站点（类型分派前）
  0xD4BC80 ubfx x1,w0,#0x10,#4; ubfx x0,w0,#0x14,#8（type/idx）
  0xD4BCBC..0xD4BCCC 描述符 memcpy 块（v5.7 D hook 0xD4BCD0 实测未来到）

5 hook + 5 cave 若各配 cave = 10 desc > 8（引擎 NDESC 上限）。本包把 5 个 cave
**连续合并进同一个 cave 区**，用一个 desc 覆盖整段（cave 合并），再 5 个 hook desc
⇒ **6 desc**，NEW = 合并区长度 + 5*4 ≤ 0x400。

cave 选址（◆ 镜像断言 stock 全零）：
  stock 零区 file 0x2000..0x2F00（任务指定）；历史 cave：v5.4 0x1DC0/0x1E84、v5.5 0x1E90/0x1F6C、
  v5.6 0x1B80/0x1C40/0x1CE0、v5.7 0x1F80/0x2040（到 0x20B8）。本包从 **0x2100 起**
  连续放置 5 个 cave（64B 对齐），避开全部历史 cave；整段 stock 全零逐字节断言。

洞（PA 0x4_1A000000 / VA 0x1_1A000000）：只读采样，只写 0xA00..0xE80，按规格分区：
  P1 0xA00 magic 0xC1C1 / count / 0xA40+idx*8 x19 / 0xA80+idx*8 x20 / 0xAC0+idx*8 x21
  P2 0xB00 magic 0xC2C2 / count / 0xB40+idx*4 u32[msg+4]
  P3 0xC00 magic 0xC3C3 / count / 0xC40/0xC60/0xC80/0xCA0+idx*4 = u32[msg+4/+0xC/+0x28/+0x40]
  P4 0xD00 magic 0xC4C4 / count / 0xD40+idx*8 x30 / 0xD80+idx*8 x0(仅当在范围) / 0xDC0+idx*4 w0
  P5 0xE00 magic 0xC5C5 / count / 0xE40+idx*8 x30(LR)

约束（build + Unicorn 双验）：只用 x10-x17 scratch；无栈帧（不动 SP）；magic/count 最先
一条 stp 落盘并立刻 dc civac + dsb ish；一切 deref 在范围守卫之后（守卫
[0x1_0F000000,0x1_40000000)，2^24 对齐 ⇒ lsr#24/sub#0x10F/cmp#0x31/b.hs 精确）；
每个 cave 尾部 dc civac 自己的写入行 + dsb；尾两条 = 原指令语义重放 + b 原 next。
  ⚠ P4/P5 原指令是 PC 相对 adrp（adrp x19/x20,#0x1_1D782000），cave 里**按语义在 cave VA
  重新编码**（目标页不变），不是逐字搬原字；P1/P2/P3 的原指令与 PC 无关，逐字重放。

运行：.venv-mac/bin/python work/s9port/probe/v58/build_v58.py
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
REPLAY_PAGE = 0x1_1D782000            # P4/P5 原 adrp 目标页（语义重放）

# ---------------- cave 区（stock 零区 file 0x2000..0x2F00） ----------------
CAVE_ZONE = (0x2000, 0x2F00)
CAVE_START = 0x2100                   # v5.7 cave 到 0x20B8 结束 ⇒ 从 0x2100 起（避开）
OLD_CAVES = {
    "v5.4": (0x1DC0, 0x1E84), "v5.5": (0x1E90, 0x1F6C),
    "v5.6": [(0x1B80, 0x1C34), (0x1C40, 0x1CDC), (0x1CE0, 0x1D5C)],
    "v5.7": [(0x1F80, 0x2018), (0x2040, 0x20C0)],
}
CAVE_ALIGN = 0x40                     # 每个 cave 64B 对齐（独立 cache line 起点）

# ---------------- 5 个 hook 站点（原字节从镜像断言） ----------------
HOOKS = {
    "p1": dict(name="fill_front_entry", file=0xD4BBC0,
               orig_expect=0xF10002BF, orig_asm="cmp x21, #0",
               replay_mode="raw", replay_expect=0xF10002BF,
               next_file=0xD4BBC4, next_word_expect=0xFA401A84,  # ccmp x20,#0,#4,ne
               cave_hole_off=0xA00, magic=0xC1C1),
    "p2": dict(name="msg4_现场", file=0xD4BBE4,
               orig_expect=0xB9400665, orig_asm="ldr w5, [x19, #4]",
               replay_mode="raw", replay_expect=0xB9400665,
               next_file=0xD4BBE8, next_word_expect=0x34000CC5,  # cbz w5,0xD4BD80
               cave_hole_off=0xB00, magic=0xC2C2),
    "p3": dict(name="before_type_dispatch", file=0xD4BC7C,
               orig_expect=0xB9400660, orig_asm="ldr w0, [x19, #4]",
               replay_mode="raw", replay_expect=0xB9400660,
               next_file=0xD4BC80, next_word_expect=0xD3504C01,  # ubfx x1,w0,#0x10,#4
               cave_hole_off=0xC00, magic=0xC3C3),
    "p4": dict(name="early_return_A_ret4", file=0xD4BD00,
               orig_expect=0xB0000013, orig_asm="adrp x19, #0x11d782000",
               replay_mode="adrp", replay_reg=19, replay_page=REPLAY_PAGE,
               next_file=0xD4BD04, next_word_expect=0x34000180,  # cbz w0,0xD4BD34
               cave_hole_off=0xD00, magic=0xC4C4),
    "p5": dict(name="early_return_B_ret2", file=0xD4BD80,
               orig_expect=0xB0000014, orig_asm="adrp x20, #0x11d782000",
               replay_mode="adrp", replay_reg=20, replay_page=REPLAY_PAGE,
               next_file=0xD4BD84, next_word_expect=0x340001A0,  # cbz w0,0xD4BDB8
               cave_hole_off=0xE00, magic=0xC5C5),
}

# 站点上下文逐字断言（防镜像漂移）
HOOK_CTX = {
    "p1": [
        (0xD4BB94, 0xAA0003F3, "mov x19,x0（msg）"),
        (0xD4BB98, 0xAA0203F4, "mov x20,x2"),
        (0xD4BBA4, 0xAA0103F5, "mov x21,x1"),
        (0xD4BBB4, 0xA901DFF6, "stp x22,x23,[sp,#0x18]"),
        (0xD4BBB8, 0xB0000016, "adrp x22,#0x1_1D782000"),
        (0xD4BBBC, 0xF9403ED7, "ldr x23,[x22,#0x78]"),
        (0xD4BBC4, 0xFA401A84, "ccmp x20,#0,#4,ne（P1 原 next）"),
        (0xD4BBC8, 0xFA401A64, "ccmp x19,#0,#4,ne"),
        (0xD4BBCC, 0xF94002E0, "ldr x0,[x23]"),
    ],
    "p2": [
        (0xD4BBD4, 0x12140000, "and w0,w0,#0x1000"),
        (0xD4BBD8, 0x54000940, "b.eq 0xD4BD00（bit12 清 ⇒ P4）"),
        (0xD4BBDC, 0xF9400681, "ldr x1,[x20,#8]"),
        (0xD4BBE0, 0xB4000901, "cbz x1,0xD4BD00（⇒ P4）"),
        (0xD4BBE8, 0x34000CC5, "cbz w5,0xD4BD80（⇒ P5，P2 原 next）"),
        (0xD4BBEC, 0xB9400E61, "ldr w1,[x19,#0xc]"),
    ],
    "p3": [
        (0xD4BC70, 0x52800001, "mov w1,#0"),
        (0xD4BC74, 0xAA1303E0, "mov x0,x19"),
        (0xD4BC78, 0x97FF8076, "bl 0x11D761E50"),
        (0xD4BC80, 0xD3504C01, "ubfx x1,w0,#0x10,#4（P3 原 next）"),
        (0xD4BC84, 0xD3546C00, "ubfx x0,w0,#0x14,#8"),
        (0xD4BC88, 0x7100101F, "cmp w0,#4"),
    ],
    "p4": [
        (0xD4BBD8, 0x54000940, "b.eq 0xD4BD00（w0=0 到达 P4）"),
        (0xD4BBE0, 0xB4000901, "cbz x1,0xD4BD00（w0=0x1000 到达 P4）"),
        (0xD4BD04, 0x34000180, "cbz w0,0xD4BD34（P4 原 next）"),
        (0xD4BD34, 0xF9404664, "ldr x4,[x19,#0x88]"),
        (0xD4BD54, 0x52800080, "mov w0,#4（P4 路径返回 4）"),
        (0xD4BD68, 0xD65F03C0, "ret"),
    ],
    "p5": [
        (0xD4BBE8, 0x34000CC5, "cbz w5,0xD4BD80（msg+4==0 到达 P5）"),
        (0xD4BD84, 0x340001A0, "cbz w0,0xD4BDB8（P5 原 next）"),
        (0xD4BDD8, 0x52800040, "mov w0,#2（P5 路径返回 2）"),
        (0xD4BDE0, 0x17FFFFDF, "b 0xD4BD5C（→ ret）"),
    ],
}

# ---------------- 洞字段布局（只写 0xA00..0xE80） ----------------
IDX = dict(
    p1_magic=0xA00, p1_count=0xA04,
    p1_x19=0xA40, p1_x20=0xA80, p1_x21=0xAC0, p1_flush=0x100,
    p2_magic=0xB00, p2_count=0xB04, p2_msg4=0xB40, p2_flush=0x80,
    p3_magic=0xC00, p3_count=0xC04,
    p3_u4=0xC40, p3_uC=0xC60, p3_u28=0xC80, p3_u40=0xCA0, p3_flush=0xC0,
    p4_magic=0xD00, p4_count=0xD04, p4_lr=0xD40, p4_x0=0xD80, p4_w0=0xDC0, p4_flush=0x100,
    p5_magic=0xE00, p5_count=0xE04, p5_lr=0xE40, p5_flush=0x80,
    hole_begin=0xA00, hole_end=0xF00,
)
IDX_MASK = 7
GUARD = dict(lo=0x1_0F000000, hi=0x1_40000000, shift=24, sub=0x10F, span=0x31)

# ================================================================ cave 汇编
# 约定：只用 x10-x17 scratch（调用者保存），不动 x0-x9/x18-x29/x30/SP；无栈帧；
#       不读写栈；magic/count 最先一条 stp 落盘并立刻 dc civac + dsb ish；
#       范围守卫 [0x1_0F000000,0x1_40000000) 在一切 deref 之前（P2/P3 的 msg 指针、P4 的 x0）。
# adrp 占位：0xDEAD00xx（tag=(w>>8)&0xFF, rd=w&0x1F）；尾 b 占位 0xBEEF0000。

ASM_P1 = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 0x1_1A000000（build 编码） */
    add     x14, x10, #0xA00            /* 洞 + 0xA00 = magic/count 行 */
    movz    w13, #0xC1C1
    ldr     w12, [x14, #4]              /* 旧 count */
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0xA00 magic / 0xA04 count++（一条 store pair） */
    and     w13, w12, #7                /* idx = count & 7 */
    dc      civac, x14                  /* magic/count 先落盘 */
    dsb     ish
    add     x11, x14, #0x40             /* 0xA40 */
    add     x11, x11, x13, lsl #3
    str     x19, [x11]                  /* 0xA40+idx*8 = x19（msg） */
    str     x20, [x11, #0x40]           /* 0xA80+idx*8 = x20 */
    str     x21, [x11, #0x80]           /* 0xAC0+idx*8 = x21 */
    add     x15, x14, #0x100            /* flush 0xA00..0xB00（4 行） */
.Lflush1:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .Lflush1
    dsb     ish
    .word   0xF10002BF                  /* 重放原指令 cmp x21,#0（保留 NZCV 语义） */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BBC4 */
"""

ASM_P2 = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    add     x14, x10, #0xB00
    movz    w13, #0xC2C2
    ldr     w12, [x14, #4]
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0xB00 magic / 0xB04 count++ */
    and     w13, w12, #7
    dc      civac, x14
    dsb     ish
    add     x12, x14, #0x40             /* 0xB40 */
    add     x12, x12, x13, lsl #2
    lsr     x15, x19, #24               /* 守卫：msg ∈ [0x1_0F000000,0x1_40000000) */
    sub     x15, x15, #0x10F
    cmp     x15, #0x31
    b.hs    .Lskip2
    ldr     w15, [x19, #4]              /* 重放前先采 w5 等价：u32[msg+4] */
    str     w15, [x12]                  /* 0xB40+idx*4 = u32[msg+4] */
.Lskip2:
    add     x15, x14, #0x80             /* flush 0xB00..0xB80（2 行） */
.Lflush2:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .Lflush2
    dsb     ish
    .word   0xB9400665                  /* 重放原指令 ldr w5,[x19,#4] */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BBE8 */
"""

ASM_P3 = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    add     x14, x10, #0xC00
    movz    w13, #0xC3C3
    ldr     w12, [x14, #4]
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0xC00 magic / 0xC04 count++ */
    and     w13, w12, #7
    dc      civac, x14
    dsb     ish
    add     x12, x14, #0x40             /* 0xC40 */
    add     x12, x12, x13, lsl #2
    lsr     x15, x19, #24               /* 守卫：msg 在范围 */
    sub     x15, x15, #0x10F
    cmp     x15, #0x31
    b.hs    .Lskip3
    ldr     w15, [x19, #4]
    str     w15, [x12]                  /* 0xC40+idx*4 = u32[msg+4] */
    ldr     w15, [x19, #0xC]
    str     w15, [x12, #0x20]           /* 0xC60+idx*4 = u32[msg+0xC] */
    ldr     w15, [x19, #0x28]
    str     w15, [x12, #0x40]           /* 0xC80+idx*4 = u32[msg+0x28] */
    ldr     w15, [x19, #0x40]
    str     w15, [x12, #0x60]           /* 0xCA0+idx*4 = u32[msg+0x40] */
.Lskip3:
    add     x15, x14, #0xC0             /* flush 0xC00..0xCC0（3 行） */
.Lflush3:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .Lflush3
    dsb     ish
    .word   0xB9400660                  /* 重放原指令 ldr w0,[x19,#4] */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BC80 */
"""

ASM_P4 = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    add     x14, x10, #0xD00
    movz    w13, #0xC4C4
    ldr     w12, [x14, #4]
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0xD00 magic / 0xD04 count++ */
    and     w13, w12, #7
    dc      civac, x14
    dsb     ish
    add     x11, x14, #0x40             /* 0xD40 */
    add     x11, x11, x13, lsl #3
    str     x30, [x11]                  /* 0xD40+idx*8 = x30（LR；本函数内恒=0xD4BBAC） */
    lsr     x15, x0, #24                /* x0 仅当在范围才落 0xD80 槽 */
    sub     x15, x15, #0x10F
    cmp     x15, #0x31
    b.hs    .Lskip4x0
    str     x0, [x11, #0x40]            /* 0xD80+idx*8 = x0（入口现场） */
.Lskip4x0:
    add     x12, x14, #0xC0             /* 0xDC0 */
    add     x12, x12, x13, lsl #2
    str     w0, [x12]                   /* 0xDC0+idx*4 = w0 当前值（0 / 0x1000） */
    add     x15, x14, #0x100            /* flush 0xD00..0xE00（4 行） */
.Lflush4:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .Lflush4
    dsb     ish
    .word   0xDEAD0113                  /* 语义重放 adrp x19,#0x1_1D782000（在 cave VA 重编码） */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BD04 */
"""

ASM_P5 = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    add     x14, x10, #0xE00
    movz    w13, #0xC5C5
    ldr     w12, [x14, #4]
    add     w12, w12, #1
    stp     w13, w12, [x14]             /* 0xE00 magic / 0xE04 count++ */
    and     w13, w12, #7
    dc      civac, x14
    dsb     ish
    add     x11, x14, #0x40             /* 0xE40 */
    add     x11, x11, x13, lsl #3
    str     x30, [x11]                  /* 0xE40+idx*8 = x30（LR；本函数内恒=0xD4BBAC） */
    add     x15, x14, #0x80             /* flush 0xE00..0xE80（2 行） */
.Lflush5:
    dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x15
    b.lo    .Lflush5
    dsb     ish
    .word   0xDEAD0114                  /* 语义重放 adrp x20,#0x1_1D782000（在 cave VA 重编码） */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BD84 */
"""

CAVE_ASM = dict(p1=ASM_P1, p2=ASM_P2, p3=ASM_P3, p4=ASM_P4, p5=ASM_P5)
CAVE_ORDER = ("p1", "p2", "p3", "p4", "p5")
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


def patch_words(code, base_va, adrp_targets, br_target):
    out = bytearray(code)
    na = nb = 0
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if (w & 0xFFFF0000) == ADRP_MAGIC:
            tag, rd = (w >> 8) & 0xFF, w & 0x1F
            assert tag in adrp_targets, tag
            struct.pack_into("<I", out, i, enc_adrp(pc, adrp_targets[tag], rd))
            na += 1
        elif (w & 0xFFFF0000) == BR_MAGIC:
            tag = w & 0xFF
            assert tag == 0, tag
            struct.pack_into("<I", out, i, enc_b(pc, br_target))
            nb += 1
    assert nb == 1, nb
    return bytes(out), na


# ---------------------------------------------------------------- 指令级静态审计
def audit_cave(kind, code, cave_va):
    """capstone 逐指令审计：adrp 页 / magic 先落盘 / 守卫 / 洞写白名单 / deref / 重放+尾 b / 无栈。"""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64_const import ARM64_OP_MEM, ARM64_OP_REG

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    ins = list(md.disasm(code, cave_va))
    assert len(ins) * 4 == len(code), (len(ins), len(code))
    norm = [x.mnemonic + " " + x.op_str.replace(" ", "").lower() for x in ins]
    h = HOOKS[kind]
    magic = h["magic"]

    # 0) adrp 页
    pages = [x.operands[1].imm for x in ins if x.mnemonic == "adrp"]
    if kind in ("p4", "p5"):
        assert pages == [HOLE["va"], REPLAY_PAGE], [hex(p) for p in pages]
    else:
        assert pages == [HOLE["va"]], [hex(p) for p in pages]

    # 1) magic/count：一条 stp w13,w12,[x14] 最先落盘；dc/dsb 紧后；顺序 dc<dsb<dc<dsb
    dc_idx = [i for i, x in enumerate(ins) if x.mnemonic == "dc"]
    dsb_idx = [i for i, x in enumerate(ins) if x.mnemonic == "dsb"]
    assert len(dc_idx) == 2 and len(dsb_idx) == 2, (dc_idx, dsb_idx)
    assert dc_idx[0] < dsb_idx[0] < dc_idx[1] < dsb_idx[1], (dc_idx, dsb_idx)
    stp_i = [i for i, x in enumerate(ins) if x.mnemonic == "stp"
             and "[x14]" in x.op_str and x.op_str.startswith("w13, w12")]
    assert len(stp_i) == 1, stp_i
    magic_i = stp_i[0]
    assert magic_i < dc_idx[0], (magic_i, dc_idx[0])
    base_off = h["cave_hole_off"]
    add14 = [i for i in range(len(ins)) if ins[i].mnemonic == "add"
             and norm[i] == "add x14,x10,#0x%x" % base_off]
    assert len(add14) == 1 and add14[0] < magic_i, (add14, magic_i)
    assert "ldr w12,[x14,#4]" in norm, [n for n in norm if "w12" in n]
    assert "mov w13,#0x%x" % magic in norm or "movz w13,#0x%x" % magic in norm, norm
    # count++ 与 idx
    assert "add w12,w12,#1" in norm and (
        "and w13,w12,#7" in norm or "and w13,w12,#0x7" in norm), norm

    # 2) 洞写白名单（store 基址 -> 立即数偏移）
    stores = []
    for i, x in enumerate(ins):
        for op in x.operands:
            if op.type == ARM64_OP_MEM and x.mnemonic.startswith("st"):
                stores.append((x.reg_name(op.mem.base), op.mem.disp & 0xFFFFFFFF))
    want = {
        "p1": [("x14", 0), ("x11", 0), ("x11", 0x40), ("x11", 0x80)],
        "p2": [("x14", 0), ("x12", 0)],
        "p3": [("x14", 0), ("x12", 0), ("x12", 0x20), ("x12", 0x40), ("x12", 0x60)],
        "p4": [("x14", 0), ("x11", 0), ("x11", 0x40), ("x12", 0)],
        "p5": [("x14", 0), ("x11", 0)],
    }[kind]
    assert sorted(stores) == sorted(want), (sorted(stores), sorted(want))

    # 3) deref 白名单 + 守卫位置（P2/P3 守卫 x19；P4 守卫 x0；P1/P5 无 deref）
    deref = []
    for i, x in enumerate(ins[:-2]):
        for op in x.operands:
            if op.type == ARM64_OP_MEM and not x.mnemonic.startswith("st"):
                base = x.reg_name(op.mem.base)
                disp = op.mem.disp & 0xFFFFFFFF
                if base in ("x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17"):
                    assert (base == "x14" and disp == 4), (base, disp)  # 只许读 count
                    continue
                deref.append((i, base, disp, x.mnemonic))
    want_deref = {
        "p1": [], "p2": [("x19", 4)],
        "p3": [("x19", 4), ("x19", 0xC), ("x19", 0x28), ("x19", 0x40)],
        "p4": [], "p5": [],
    }[kind]
    assert sorted((b, d) for _, b, d, _ in deref) == sorted(want_deref), deref
    if kind in ("p2", "p3"):
        g = [i for i in range(len(ins)) if norm[i] == "lsr x15,x19,#0x18"]
        assert len(g) == 1, g
        g = g[0]
        assert norm[g + 1] == "sub x15,x15,#0x10f" and norm[g + 2] == "cmp x15,#0x31" \
            and ins[g + 3].mnemonic == "b.hs", norm[g:g + 4]
        assert dc_idx[0] < g, (dc_idx[0], g)
        assert all(i > g for i, *_ in deref), deref
    if kind == "p4":
        g = [i for i in range(len(ins)) if norm[i] == "lsr x15,x0,#0x18"]
        assert len(g) == 1, g
        g = g[0]
        assert norm[g + 1] == "sub x15,x15,#0x10f" and norm[g + 2] == "cmp x15,#0x31" \
            and ins[g + 3].mnemonic == "b.hs", norm[g:g + 4]

    # 4) flush 循环终点存在（add x15,x14,#<总写跨度>）
    flush_span = {"p1": 0x100, "p2": 0x80, "p3": 0xC0, "p4": 0x100, "p5": 0x80}[kind]
    assert ("add x15,x14,#0x%x" % flush_span) in norm, (kind, norm)

    # 5) 主体（除最后两条重放/b）寄存器写白名单 = x10-x17
    body = ins[:-2]
    writes = set()
    WRITERS = ("adrp", "add", "sub", "lsr", "and", "ldr", "mov", "movz")
    for x in body:
        if x.mnemonic in WRITERS and x.operands and x.operands[0].type == ARM64_OP_REG:
            writes.add(x.reg_name(x.operands[0].reg))
    allowed = {"x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17",
               "w12", "w13", "w15"}
    assert writes <= allowed, ("cave 主体写了 scratch 白名单外寄存器", sorted(writes))
    assert not any("[sp" in x.op_str or "sp, " in x.op_str for x in ins), "cave 不得动栈"

    # 6) 尾两条 = 原指令语义重放 + b 原 next
    replay = struct.unpack_from("<I", code, len(code) - 8)[0]
    last = struct.unpack_from("<I", code, len(code) - 4)[0]
    tail_pc = cave_va + len(code) - 4
    if h["replay_mode"] == "raw":
        assert replay == h["replay_expect"], hex(replay)
        assert ins[-2].mnemonic in ("cmp", "ldr", "mov", "subs"), ins[-2].mnemonic
    else:
        rd = h["replay_reg"]
        assert ins[-2].mnemonic == "adrp" and \
            ins[-2].reg_name(ins[-2].operands[0].reg) == "x%d" % rd, \
            (ins[-2].mnemonic, ins[-2].op_str)
        assert dec_adrp_target(cave_va + len(code) - 8, replay) == h["replay_page"], \
            hex(dec_adrp_target(cave_va + len(code) - 8, replay))
    assert dec_b_target(tail_pc, last) == APP_VA + h["next_file"], \
        hex(dec_b_target(tail_pc, last))
    # 条件分支都落在 cave 内
    for i, x in enumerate(ins):
        if x.mnemonic.startswith("b."):
            t = (x.operands[-1].imm - cave_va) // 4
            assert 0 <= t < len(ins), ("branch out", i, t)
    return dict(insn=len(ins), code_len=len(code),
                adrp_pages=[hex(p) for p in pages],
                dc_civac=len(dc_idx), dsb=len(dsb_idx),
                guard=("x19" if kind in ("p2", "p3") else ("x0" if kind == "p4" else None)),
                deref=[(b, hex(d)) for _, b, d, _ in deref],
                stores=[(b, hex(d)) for b, d in stores],
                replay=hex(replay), replay_mode=h["replay_mode"],
                tail_b=hex(dec_b_target(tail_pc, last)))


# ---------------------------------------------------------------- 构建主流程
def main():
    img = APP.read_bytes()
    sha = hashlib.sha256(img).hexdigest()
    assert len(img) == APP_SIZE, len(img)
    assert sha == APP_SHA256, sha

    # ---- 0) 站点原字节从镜像断言 ----
    print("=== 0) 5 个 hook 站点原字节（从 work/compress_pr_app.bin 断言）===")
    for k in CAVE_ORDER:
        h = HOOKS[k]
        w = struct.unpack_from("<I", img, h["file"])[0]
        assert w == h["orig_expect"], (k, hex(w), hex(h["orig_expect"]))
        h["orig_le"] = w.to_bytes(4, "little").hex()
        h["site_va"] = APP_VA + h["file"]
        h["site_pa"] = APP_PA + h["file"]
        nw = struct.unpack_from("<I", img, h["next_file"])[0]
        h["next_word"] = nw
        assert nw == h["next_word_expect"], (k, hex(nw), hex(h["next_word_expect"]))
        h["next_va"] = APP_VA + h["next_file"]
        print("  %-2s file %#08X VA %#011X PA %#011X orig %s (%s)  next %#08X"
              % (k, h["file"], h["site_va"], h["site_pa"], h["orig_le"],
                 h["orig_asm"], h["next_file"]))
        for f, ew, note in HOOK_CTX[k]:
            aw = struct.unpack_from("<I", img, f)[0]
            assert aw == ew, (k, hex(f), hex(aw), hex(ew))
    # P4/P5 adrp 目标页复核
    for k in ("p4", "p5"):
        h = HOOKS[k]
        assert dec_adrp_target(h["site_va"], h["orig_expect"]) == REPLAY_PAGE, k
    print("  P4/P5 原 adrp 目标页 = %#x OK；HOOK_CTX 全部逐字一致" % REPLAY_PAGE)

    # ---- 1) cave 选址：stock 零区 + 避开历史 cave ----
    print("\n=== 1) cave 选址（stock 零填充 + capstone 审计）===")
    zone = img[CAVE_ZONE[0]:CAVE_ZONE[1]]
    assert not any(zone), "file 0x2000..0x2F00 应为 stock 零填充"
    print("  file 0x2000..0x2F00（%dB）stock 全零 OK" % len(zone))
    for tag, rng in OLD_CAVES.items():
        for lo, hi in (rng if isinstance(rng, list) else [rng]):
            print("  避开 %s cave %#06X..%#06X" % (tag, lo, hi))
            assert hi <= CAVE_START, (tag, hex(hi), "应 <= 0x2100")

    # 先汇编（尺寸），再按 64B 对齐连续排布
    raw = {k: assemble(CAVE_ASM[k]) for k in CAVE_ORDER}
    layout, cur = {}, CAVE_START
    for k in CAVE_ORDER:
        cur = (cur + CAVE_ALIGN - 1) // CAVE_ALIGN * CAVE_ALIGN
        layout[k] = dict(file=cur, len=len(raw[k]))
        cur += len(raw[k])
    merged_begin, merged_end = CAVE_START, cur
    merged_len = merged_end - merged_begin
    print("  尺寸：%s ⇒ 合并区 file %#06X..%#06X（%dB）"
          % (", ".join("%s %dB" % (k, layout[k]["len"]) for k in CAVE_ORDER),
             merged_begin, merged_end, merged_len))

    merged = bytearray(merged_len)     # stock 零 + 各 cave 切片
    caves, audits, cave_codes = {}, {}, {}
    for k in CAVE_ORDER:
        h, L = HOOKS[k], layout[k]
        file0 = L["file"]
        va0 = APP_VA + file0
        adrp_targets = {0: HOLE["va"]}
        if h["replay_mode"] == "adrp":
            adrp_targets[1] = h["replay_page"]
        code, na = patch_words(raw[k], va0, adrp_targets, APP_VA + h["next_file"])
        assert len(code) == L["len"]
        assert na == len(adrp_targets), (k, na)
        # stock 零区断言：cave 覆盖的 stock 字节必须全零
        assert not any(img[file0:file0 + len(code)]), (k, "cave span 非 stock 零")
        aud = audit_cave(k, code, va0)
        merged[file0 - merged_begin:file0 - merged_begin + len(code)] = code
        caves[k] = dict(file=file0, va=va0, pa=APP_PA + file0,
                        va_hex="0x1_%X" % va0, pa_hex="0x4_%X" % (APP_PA + file0),
                        len=len(code), insn=aud["insn"],
                        off_in_merged=file0 - merged_begin,
                        sha256=hashlib.sha256(code).hexdigest(),
                        stock_zero_span=[hex(file0), hex(file0 + len(code))],
                        adrp_pages=aud["adrp_pages"], guard=aud["guard"],
                        replay_mode=aud["replay_mode"])
        audits[k] = aud
        cave_codes[k] = code
        print("  cave_%s file %#06X..%#06X VA %#011X len %3dB/%2d insn  adrp %s  "
              "guard=%s  tail -> %s"
              % (k, file0, file0 + len(code), va0, len(code), aud["insn"],
                 [hex(int(p, 16)) for p in aud["adrp_pages"]], aud["guard"], aud["tail_b"]))
    assert merged_begin >= CAVE_ZONE[0] and merged_end <= CAVE_ZONE[1]
    merged_bytes = bytes(merged)
    print("  合并 cave 区 file %#06X..%#06X VA %#011X..%#011X len=%dB（含对齐空洞，全零）"
          % (merged_begin, merged_end, APP_VA + merged_begin, APP_VA + merged_end,
             merged_len))
    # 合并区 = stock 零 + 各 cave 切片；对齐空洞必须保持 0
    expect = bytearray(merged_len)
    for k in CAVE_ORDER:
        off = layout[k]["file"] - merged_begin
        expect[off:off + layout[k]["len"]] = cave_codes[k]
    assert bytes(expect) == merged_bytes, "合并区内容与 5 cave 切片不一致"
    total_cave = sum(c["len"] for c in caves.values())
    print("  5 cave 合计 %dB；合并 desc 长度 %dB" % (total_cave, merged_len))

    # ---- 2) hook 新字节（b cave） ----
    print("\n=== 2) hook 新字（b cave）===")
    for k in CAVE_ORDER:
        h = HOOKS[k]
        cva = caves[k]["va"]
        nw = enc_b(h["site_va"], cva)
        assert dec_b_target(h["site_va"], nw) == cva
        h["new_word"] = nw
        h["new_le"] = nw.to_bytes(4, "little").hex()
        h["new_asm"] = "b #%#x" % cva
        h["target_va"] = cva
        print("  %-2s %#08X -> %#08X  %s -> %s"
              % (k, h["site_va"], cva, h["orig_le"], h["new_le"]))

    # ---- 3) staging 计划（6 desc：合并 cave + 5 hook） ----
    print("\n=== 3) staging 计划（6 desc：1 合并 cave + 5 hook）===")
    descs, newbuf = [], bytearray()
    descs.append(dict(i=0, src="cave_merged.bin", kind="merged",
                      dst_pa=APP_PA + merged_begin, dst_va=APP_VA + merged_begin,
                      file=merged_begin, len=merged_len, src_off=0,
                      new="cave_merged.bin（5 cave 连续 + 64B 对齐空洞，sha %s）"
                          % hashlib.sha256(merged_bytes).hexdigest()[:12],
                      exp=None,
                      exp_rule="EXP=现场 live（门禁：stock 全零或 == 本包合并区）"))
    newbuf += merged_bytes
    for k in CAVE_ORDER:
        h = HOOKS[k]
        descs.append(dict(i=len(descs), src="hook_%s" % k, kind=k,
                          dst_pa=h["site_pa"], dst_va=h["site_va"],
                          file=h["file"], len=4, src_off=len(newbuf),
                          new="b #%#x（本包）" % caves[k]["va"],
                          exp=None,
                          exp_rule="EXP=现场 live，门禁 ∈ {stock 原字, 本包 b}"))
        newbuf += struct.pack("<I", h["new_word"])
    NEW = bytes(newbuf)
    assert len(NEW) == merged_len + 5 * 4
    assert len(NEW) <= 0x400, "NEW %dB > 0x400" % len(NEW)
    assert len(descs) <= 8, len(descs)
    desc_bytes = b"".join(struct.pack("<QII", d["dst_pa"], d["len"], d["src_off"])
                          for d in descs)
    for d in descs:
        print("  [%d] %-14s dst PA %#011X len %4d src_off %4d  %s"
              % (d["i"], d["src"], d["dst_pa"], d["len"], d["src_off"], d["new"]))
    print("  NEW=%dB NDESC=%d DESC=%s" % (len(NEW), len(descs), desc_bytes.hex()))

    # ---- 4) 洞字段表 ----
    fields = []

    def add(off, size, name, meaning):
        fields.append(dict(off=off, size=size, name=name, meaning=meaning))

    add(IDX["p1_magic"], 4, "P1_magic", "0xC1C1 = 前段入口(0xD4BBC0) 执行过")
    add(IDX["p1_count"], 4, "P1_count", "P1 命中次数（idx=count&7）")
    for i in range(8):
        add(IDX["p1_x19"] + i * 8, 8, "P1_x19[%d]" % i, "x19 = msg（入口参数）")
    for i in range(8):
        add(IDX["p1_x20"] + i * 8, 8, "P1_x20[%d]" % i, "x20 = 入口 x2")
    for i in range(8):
        add(IDX["p1_x21"] + i * 8, 8, "P1_x21[%d]" % i, "x21 = 入口 x1")
    add(IDX["p2_magic"], 4, "P2_magic", "0xC2C2 = msg+4 现场(0xD4BBE4) 执行过")
    add(IDX["p2_count"], 4, "P2_count", "P2 命中次数")
    for i in range(8):
        add(IDX["p2_msg4"] + i * 4, 4, "P2_msg4[%d]" % i, "u32[msg+4]（cbz w5 门值）")
    add(IDX["p3_magic"], 4, "P3_magic", "0xC3C3 = 类型分派前(0xD4BC7C) 执行过")
    add(IDX["p3_count"], 4, "P3_count", "P3 命中次数")
    for nm, off, mean in (("p3_u4", IDX["p3_u4"], "u32[msg+4]"),
                          ("p3_uC", IDX["p3_uC"], "u32[msg+0xC]"),
                          ("p3_u28", IDX["p3_u28"], "u32[msg+0x28]"),
                          ("p3_u40", IDX["p3_u40"], "u32[msg+0x40]")):
        for i in range(8):
            add(off + i * 4, 4, "%s[%d]" % (nm, i), mean)
    add(IDX["p4_magic"], 4, "P4_magic", "0xC4C4 = 早退路径 A(0xD4BD00, 返回 4) 执行过")
    add(IDX["p4_count"], 4, "P4_count", "P4 命中次数")
    for i in range(8):
        add(IDX["p4_lr"] + i * 8, 8, "P4_x30[%d]" % i, "x30（本函数内恒=0xD4BBAC）")
    for i in range(8):
        add(IDX["p4_x0"] + i * 8, 8, "P4_x0[%d]" % i, "x0（仅当在范围才写；否则保持 0）")
    for i in range(8):
        add(IDX["p4_w0"] + i * 4, 4, "P4_w0[%d]" % i,
            "w0 当前值：0=0xD4BBD8 分支到达（bit12 清）；0x1000=0xD4BBE0 分支到达（x1=0）")
    add(IDX["p5_magic"], 4, "P5_magic", "0xC5C5 = 早退路径 B(0xD4BD80, 返回 2) 执行过")
    add(IDX["p5_count"], 4, "P5_count", "P5 命中次数")
    for i in range(8):
        add(IDX["p5_lr"] + i * 8, 8, "P5_x30[%d]" % i, "x30（本函数内恒=0xD4BBAC）")

    # ---- 5) 判读元数据 ----
    judge_meta = dict(
        hole=dict(begin=hex(IDX["hole_begin"]), end=hex(IDX["hole_end"]),
                  read_segments=[
                      [hex(IDX["p1_magic"]), hex(IDX["p1_magic"] + 0x100)],
                      [hex(IDX["p2_magic"]), hex(IDX["p2_msg4"] + 0x20)],
                      [hex(IDX["p3_magic"]), hex(IDX["p3_u40"] + 0x20)],
                      [hex(IDX["p4_magic"]), hex(IDX["p4_w0"] + 0x20)],
                      [hex(IDX["p5_magic"]), hex(IDX["p5_lr"] + 0x20)],
                  ]),
        magics={k: HI for k, HI in (("p1", 0xC1C1), ("p2", 0xC2C2), ("p3", 0xC3C3),
                                    ("p4", 0xC4C4), ("p5", 0xC5C5))},
        chain=dict(
            fn="fill 函数 file 0xD4BB90；thunk file 0x8CB1B0 `b 0xD4BB90`（v5.6 21 次/30s）",
            front_gate_0="0xD4BBAC tst w0,#0xff; 0xD4BBB0 b.eq 0xD4BD6C（→ ret 1）"
                         "—— 本包未埋点，P1=0 时提示早退在此",
            p1="0xD4BBC0 cmp x21,#0：入口三参存活",
            p2="0xD4BBE4 ldr w5,[x19,#4]：msg+4 被读出（0xD4BBE8 cbz w5→P5）",
            p3="0xD4BC7C ldr w0,[x19,#4]：到达类型分派（ubfx type/idx 之前）",
            p4="0xD4BD00 adrp x19：早退 A（0xD4BD54 mov w0,#4 / ret）；w0∈{0,0x1000} 区分来路",
            p5="0xD4BD80 adrp x20：早退 B（0xD4BDD8 mov w0,#2 / ret）",
            dispatch="0xD4BC80 ubfx x1,w0,#0x10,#4; 0xD4BC84 ubfx x0,w0,#0x14,#8; "
                     "0xD4BC88 cmp w0,#4 ...",
            memcpy="0xD4BCBC..0xD4BCCC 描述符 memcpy（v5.7 D hook 0xD4BCD0 实测 count=0）",
        ),
        labels=["P1_NOT_RUN", "INCONSISTENT_COUNTERS",
                "EARLY_RETURN_BEFORE_DISPATCH", "REACHED_TYPE_DISPATCH"],
        decision_order=[
            "P1=0 且其它全 0 ⇒ P1_NOT_RUN（thunk 未执行/未录制/未装，或早退在 0xD4BBB0 门之前）",
            "P1>0 且 P3=0 ⇒ EARLY_RETURN_BEFORE_DISPATCH：在 0xD4BBC0..0xD4BC7C 之间提前返回；"
            "看 P2/P4/P5 次数定位：P2>0⇒已过 msg+4 读；P4>0⇒经 0xD4BD00（返回 4，w0 区分 bit12/x1）；"
            "P5>0⇒经 0xD4BD80（返回 2，msg+4==0 门）；P2/P4/P5 全 0 且 P3=0⇒早退在 P2 之前且非 P4/P5"
            "（0xD4BBD8 之前不可能，故查 0xD4BBB0 之后的其它路径/采样缺失）",
            "P1>0 且 P3>0 ⇒ REACHED_TYPE_DISPATCH：前段门全过，若 v5.7 D hook 仍 0 ⇒ "
            "看 P3 样本 msg+0x28/msg+0x40/msg+4 与类型分派后分支（0xD4BC88 cmp w0,#4 等）",
            "P2..P5 有命中但 P1=0 ⇒ INCONSISTENT_COUNTERS（旧残留/采样缺失，按各 site magic 判读）",
        ],
        static_notes=[
            "P1 站点在 0xD4BBAC/0xD4BBB0 门（tst w0,#0xff）之后：P1=0 但 thunk 有命中 ⇒ "
            "早退在前置门（返回 1），本包不覆盖该门。",
            "P4 的 w0：0xD4BBD8 b.eq（and w0,w0,#0x1000==0）到达时 w0=0；"
            "0xD4BBE0 cbz x1（x1=[x20+8]==0，bit12 已置）到达时 w0=0x1000。",
            "P4/P5 的 x30 在本函数内被 0xD4BBA8 bl 覆盖为 0xD4BBAC，只作现场自洽校验。",
            "P2/P3 cave 的 deref 有范围守卫 [0x1_0F000000,0x1_40000000)；P4 的 x0 落槽也做范围守卫。",
        ],
    )

    # ---- 6) 写产物 ----
    print("\n=== 6) 写产物 ===")
    (HERE / "cave_merged.bin").write_bytes(merged_bytes)
    for k in CAVE_ORDER:
        (HERE / ("cave_%s.bin" % k)).write_bytes(cave_codes[k])
    print("  cave_merged.bin %dB sha %s"
          % (len(merged_bytes), hashlib.sha256(merged_bytes).hexdigest()[:16]))

    meta = dict(
        version="v5.8",
        name="fill 函数前段门探针（P1 entry / P2 msg+4 / P3 类型分派前 / P4 早退A / P5 早退B）",
        generated_by="work/s9port/probe/v58/build_v58.py",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va_base="0x1_1CA36000", pa_base="0x4_1CA36000",
                 file_rule="file = VA - 0x1_1CA36000"),
        hole=dict(va="0x1_1A000000", pa="0x4_1A000000",
                  write_range=[IDX["hole_begin"], IDX["hole_end"]],
                  fields=fields),
        caves=caves,
        cave_merged=dict(file=merged_begin, end=merged_end, len=merged_len,
                         va=APP_VA + merged_begin, pa=APP_PA + merged_begin,
                         va_hex="0x1_%X" % (APP_VA + merged_begin),
                         pa_hex="0x4_%X" % (APP_PA + merged_begin),
                         sha256=hashlib.sha256(merged_bytes).hexdigest(),
                         layout="5 cave 连续、每个 64B 对齐；空洞全零",
                         order=list(CAVE_ORDER)),
        hooks={k: {kk: vv for kk, vv in v.items()
                   if kk != "next_word_expect"}
               for k, v in HOOKS.items()},
        hook_context={k: [dict(file=f, word="0x%08X" % w, note=n) for f, w, n in v]
                      for k, v in HOOK_CTX.items()},
        audit=audits,
        cave_layout=dict(
            zone=[hex(CAVE_ZONE[0]), hex(CAVE_ZONE[1])],
            stock_zero_zone=True,
            start=hex(CAVE_START),
            avoids={k: ([hex(v[0]), hex(v[1])] if not isinstance(v, list)
                        else [[hex(a), hex(b)] for a, b in v])
                    for k, v in OLD_CAVES.items()},
            merged=dict(file=[hex(merged_begin), hex(merged_end)], len=merged_len),
            total_cave_len=total_cave,
            task_note="5 cave 连续合并进一个 desc 以保持 NDESC=6 ≤ 8（引擎上限）；"
                      "对齐空洞全零仍受同一 desc 覆盖（写入零到 stock 零，语义无变化）。",
        ),
        stage=dict(descs=descs, ndesc=len(descs), desc_bytes_hex=desc_bytes.hex(),
                   new_total=len(NEW), exp_total=len(NEW), limit="0x400", flags=1,
                   flags_note="代码补丁必须 MB_FLAGS=1（ic ialluis）",
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x1000)],
                   gate_rule=dict(
                       cave="live 合并区 ∈ {stock 全零, 本包 cave_merged.bin}（旧残留/脏值 ⇒ abort）",
                       hook="live ∈ {stock 原字, 本包 b 编码}",
                       exp_note="EXP = 现场 live 值（门禁校验通过后回填）；NEW = 本包字节")),
        judge=judge_meta,
        evidence_refs=dict(
            v54="work/s9port/probe/v54/（Begin thunk 探针）",
            v55="work/s9port/probe/v55/（End record 探针）",
            v56="work/s9port/probe/v56/（填充链探针：thunk 21 次/30s、msg+4 非 0）",
            v57="work/s9port/probe/v57/（memcpy 后 D hook 0xD4BCD0 实测 count=0）",
        ),
        sha256=dict(new=hashlib.sha256(NEW).hexdigest(),
                    merged=hashlib.sha256(merged_bytes).hexdigest(),
                    caves={k: hashlib.sha256(v).hexdigest() for k, v in cave_codes.items()},
                    desc=hashlib.sha256(desc_bytes).hexdigest()),
    )
    (HERE / "build_v58.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print("  build_v58.json %d B" % (HERE / "build_v58.json").stat().st_size)
    print("\n=== 汇总 ===")
    print("  cave: 合并 %dB @file %#06X..%#06X（5 cave：%s）"
          % (merged_len, merged_begin, merged_end,
             ", ".join("%s %dB@%#x" % (k, caves[k]["len"], caves[k]["file"])
                       for k in CAVE_ORDER)))
    print("  hook: %s" % ", ".join("%s file %#x %s->%s" % (k, HOOKS[k]["file"],
                                                          HOOKS[k]["orig_le"],
                                                          HOOKS[k]["new_le"])
                                   for k in CAVE_ORDER))
    print("  NEW=%dB NDESC=%d 洞写 0xA00..0xE7F  MB_FLAGS=1" % (len(NEW), len(descs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

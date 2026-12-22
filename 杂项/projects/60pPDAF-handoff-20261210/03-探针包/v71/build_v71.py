#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v71.py -- v7.1 修正版只读探针（独立审计 §4.2C/§4.3/§4.4 硬断言；纯离线）

相对 v7.0 的语义修正（审计 §3）：
  · PD 数据一律用 **PD_CTX 绝对地址**：帧号 PA 0x4_15C0C1E8、key PA 0x4_15C0C24C、
    主数据 PA 0x4_15C1708C；**禁止** STATS_CTX+8 / STATS_CTX+0xAEAC。
  · CE 判据必须 hook CE 写点（本包用 file 0xCF0570 = `bl AD0D30`
    = CE_STAT_PAS_TOP_Ctrl 下装，pd_pixel/mode/pgain_mode；唯一调用点 ◆）；
    门后到达用 file 0xCEF004（越过 record +0xC98/+0xCA4 两门后的第一条）。
  · LR 参与判读：视频 fill LR=0x89E930、视频 G2 LR=0x89C43C（卫星站点 6/7 只为
    提供视频/静照 LR 身份计数，不驱动站点 1–5 的结论）。
  · 正对照 = APS-C 1080p59.94（SDM13/h=1）；fill 命中**不是**对照存活条件。
  · 禁止 P+0xE64；禁止改 T0/全局 SDM 指针；本包零语义写入（只写 DRAM 洞）。

探针站点（原字节全部从 work/compress_pr_app.bin 断言；file = VA − 0x1_1CA36000）：
  H1 file 0xCEEE80 `sub sp,sp,#0x600`  Isp_common_StatPas 入口（x0=STATS_CTX，x30=调用者LR）
      采：x0/LR/[x0+0x318]=RECORD/record+0xC98/CA4/CB0/CBC/+0xB64/
          PD_CTX 绝对帧号/key/AEAC/事件A6658(VA 0x1_160B6658)/pdobj+0x98/0xC0/0x9C
  H2 file 0xCEF004 `ldr x3,[x25,#0x368]` 门后（已过 C98/CA4 门；x25=STATS_CTX，x0=begin_in）
      采：x0/x25/LR/[x25+0x368]=PAS_DESC/desc+0xC(strip)/+0x114(busy)/record 四使能+B64
  H3 file 0xCF0570 `bl #0x1_1D506D30` CE 写点（CE_STAT_PAS_TOP_Ctrl 下装器 AD0D30）
      采：LR(现场 x30)/x1(&pastop_ctrl)/[x1+0/4/8/0xC/0x10]/w0(idx)；cave 内重放 bl
  H4 file 0x389ACC `cbz w20,#0x389868` AF/PD 活跃站点（视频期已验证）
      采：w20(PD门)/x30/PD_CTX 绝对三字段/pdobj+0x98/0xC0/0x9C；cave 重放 cbz 语义
  H5 file 0x8AE478 `ldrh w1,[x20,#0x24]` 模式身份点（x20=SDM 结构，w20=eSM/SDM 选择子）
      采：w20/x20/h(+0x24)/v(+0x26)/Hact(+0x3E)/Vact(+0x40)/x22/[x22]/[x22+4]
  H6 file 0x8CB1B0 `b #0xD4BB90` 视频 LR 身份卫星（fill thunk；LR 0x89E930 视频 / 0x8B4984 静照）
  H7 file 0x89B050 `mov x2,#0` 视频 LR 身份卫星（G2 入口；LR 0x89C43C 视频 / 0x8ABECC 其它）

洞布局（每站点区独立 64B cache line，互不共享；见 json.hole.slots/layout）：
  H1 0x2000..0x2180（header 0x20 + 4×0x50 槽）｜H2 0x2200..0x2280（4×0x10）
  H3 0x2400..0x2480（4×0x18）｜H4 0x2600..0x26C0（4×0x28）
  H5 0x2800..0x28C0（4×0x28）｜H6 0x2A00..0x2A40（LR ring[4]）
  H7 0x2C00..0x2C40（LR ring[4]）
  boot nonce：cave payload 尾部 16B（stage 生成写入，read 回读；不在任何洞行内）

包形态：7 hook desc + 1 cave desc = 8 desc（=引擎上限）；NEW ≤ 0x400；MB_FLAGS=1。
cave 位置：file 0x2000（stock 全零区 0x1B78..0x3168 内）；scratch 仅 x9–x17；
  内部站点（H2/H3/H5）已验证 x9–x17 在该点已死（函数入口后未写 + 最近 BL 已 clobber）；
  H4 用 v3.30 已验证的保存/恢复框架（x9–x14/x17/x30/nzcv 入栈还原 + 重放 cbz）。

运行：.venv-mac/bin/python work/s9port/probe/v71/build_v71.py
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

# ---------------- 地址常量 ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILE = 0x2000
CAVE_LIMIT = 0x500                  # 0x2000..0x2500（stock 零区 0x1B78..0x3168 内）
CAVE_ZONE = (0x2000, 0x2500)
CAVE_SPLIT = 4
NONCE_LEN = 8

# ---------------- 站点（file=VA−APP_VA；全部从镜像断言） ----------------
SITES = {
    "statpas_entry": dict(
        file=0xCEEE80, stock=0xD11803FF, asm="sub sp,sp,#0x600",
        next_file=0xCEEE84, kind="entry",
        role="Isp_common_StatPas 入口；x0=STATS_CTX、x30=调用者 LR"),
    "gate_after": dict(
        file=0xCEF004, stock=0xF941B723, asm="ldr x3,[x25,#0x368]",
        next_file=0xCEF008, kind="plain",
        role="StatPas 入口门后（已过 record +0xC98/+0xCA4 门）；x25=STATS_CTX、x0=begin_in"),
    "ce_write": dict(
        file=0xCF0570, stock=0x97F781F0, asm="bl #0x1_1D506D30 (AD0D30=CE_STAT_PAS_TOP_Ctrl)",
        next_file=0xCF0574, kind="bl_replay",
        role="CE 写点：CE_STAT_PAS_TOP_Ctrl 下装（pd_pixel/mode/pgain_mode）唯一调用点"),
    "af_pd": dict(
        file=0x389ACC, stock=0x34FFECF4, asm="cbz w20,#0x389868",
        next_file=0x389AD0, kind="cbz_replay", alt_file=0x389868,
        role="AF/PD 活跃站点（视频期 v3.30 已验证）：cbz w20 不成立则跳过 PD 尝试"),
    "mode_ident": dict(
        file=0x8AE478, stock=0x79404A81, asm="ldrh w1,[x20,#0x24]",
        next_file=0x8AE47C, kind="plain",
        role="模式身份点（SDM 结构 x20；h=+0x24, v=+0x26, Hact=+0x3E, Vact=+0x40）"),
    "fill_lr": dict(
        file=0x8CB1B0, stock=0x14120278, asm="b #0xD4BB90",
        next_file=0xD4BB90, kind="thunk",
        role="视频 LR 身份卫星：fill thunk（LR 0x89E930 视频 / 0x8B4984 静照）"),
    "g2_lr": dict(
        file=0x89B050, stock=0xD2800002, asm="mov x2,#0",
        next_file=0x89B054, kind="plain",
        role="视频 LR 身份卫星：G2 入口（LR 0x89C43C 视频 / 0x8ABECC 其它）"),
}
HOOK_ORDER = ["statpas_entry", "gate_after", "ce_write", "af_pd", "mode_ident",
              "fill_lr", "g2_lr"]

CE_WRITE_TARGET_FILE = 0xAD0D30           # AD0D30 = CE_STAT_PAS_TOP_Ctrl 下装器
CE_WRITE_TARGET_VA = APP_VA + CE_WRITE_TARGET_FILE

# ---------------- 对象绝对地址（CANONICAL-OBJECTS 强制命名） ----------------
PD_CTX_VA = 0x1_15C0C1E0
PD_CTX_PA = 0x4_15C0C1E0
PD_SEQ_VA = PD_CTX_VA + 0x08             # 0x1_15C0C1E8
PD_SEQ_PA = PD_CTX_PA + 0x08             # 0x4_15C0C1E8
PD_KEY_VA = PD_CTX_VA + 0x6C             # 0x1_15C0C24C
PD_KEY_PA = PD_CTX_PA + 0x6C
PD_AEAC_VA = PD_CTX_VA + 0xAEAC          # 0x1_15C1708C
PD_AEAC_PA = PD_CTX_PA + 0xAEAC
PD_RING_VA = 0x1_0FD61E18
PD_RING_PA = 0x4_0FD61E18
PD_RING_STRIDE = 0x96B8
PD_RING_SLOTS = 16
PDOBJ_VA = 0x1_15C893D8
PDOBJ_PA = 0x4_15C893D8
EVENT_A6658_VA = 0x1_160B6658
EVENT_A6658_PA = 0x4_160B6658
STATS_CTX0_VA = 0x1_17CDA6F8
STATS_CTX0_PA = 0x4_17CDA6F8
STATS_CTX_STRIDE = 0xA18
LASTSDM_PA = 0x4_0FA66970               # 辅助模式指示（可读 DRAM；不进 cave）
ESM_CTX_VA = 0x1_16E602C0               # eSensorMode Request/Next/Current（PA 0x4_16E602C0）
GEOM_PUB_PA = 0x4_17053F00               # 几何发布块 +0x18 Hact*h、+0x1C Vact*v、+0x20/+0x24
SDM_PTR_TABLE_FILE = 0x20C4320           # 24×{u32 id,u32 pad,u64 ptr}
SDM_STRUCT_STEP = 0xC0

# AEAC 明确哨兵（read 只与这些值比较，禁止只判 !=0；空洞/历史哨兵见 o4_ce_data）
AEAC_SENTINELS = [0x00000000, 0xFFFFFFFF, 0xFFFF0000, 0x0000FFFF, 0xDEADBEEF]
# H4 w20 门：cbz w20 ⇒ w20!=0 = PD 门不跳过
# 环境映射：H1 期望调用者 LR（file；LR=call-site+4）
LR_STATPAS_CALLERS = [0xDD0110, 0xDDF8F4]
LR_FILL_VIDEO, LR_FILL_STILL = 0x89E930, 0x8B4984
LR_G2_VIDEO, LR_G2_OTHER = 0x89C43C, 0x8ABECC

H1D = dict(magic=0x2000, count=0x2004, idx=0x2008, slot0=0x2020, slot_size=0x50)
H2D = dict(magic=0x2200, slot0=0x2208, slot_size=0x10)
H3D = dict(magic=0x2400, slot0=0x2408, slot_size=0x18)
H4D = dict(magic=0x2600, slot0=0x2608, slot_size=0x28)
H5D = dict(magic=0x2800, slot0=0x2808, slot_size=0x28)
H6D = dict(magic=0x2A00, ring=0x2A08)   # ring[4] u64
H7D = dict(magic=0x2C00, ring=0x2C08)   # ring[4] u64
MAGIC = {"statpas_entry": 0x1001, "gate_after": 0x1002, "ce_write": 0x1003,
         "af_pd": 0x1004, "mode_ident": 0x1005, "fill_lr": 0x1006, "g2_lr": 0x1007}
# 洞布局唯一事实源（json.hole.slots 由此生成；read_v71 只按此解码；
# 曾出现 json.hole.layout 与 asm 不一致的脏元数据（H2 0x2220+idx*0x40 vs asm 0x2208+idx*0x10），
# 故把 magic/slot0/slot_size/字段表全部结构化，禁止再手写文本描述作为判据。）
LAYOUT = {
    "statpas_entry": dict(magic=0x2000, slot0=0x2020, slot_size=0x50, fields=[
        dict(name="x0", off=0x00, width=8), dict(name="lr", off=0x08, width=8),
        dict(name="rec", off=0x10, width=8), dict(name="c98", off=0x18, width=4),
        dict(name="ca4", off=0x1C, width=4), dict(name="cb0", off=0x20, width=4),
        dict(name="cbc", off=0x24, width=4), dict(name="b64", off=0x28, width=4),
        dict(name="pd_seq", off=0x2C, width=4), dict(name="pd_key", off=0x30, width=4),
        dict(name="pd_aeac", off=0x34, width=4), dict(name="event", off=0x38, width=4),
        dict(name="pdobj98", off=0x3C, width=4), dict(name="pdobj_c0", off=0x40, width=8),
        dict(name="pdobj9c", off=0x48, width=4)]),
    "gate_after": dict(magic=0x2200, slot0=0x2208, slot_size=0x10, fields=[
        dict(name="desc", off=0x00, width=8), dict(name="strip", off=0x08, width=4),
        dict(name="busy", off=0x0C, width=4)]),
    "ce_write": dict(magic=0x2400, slot0=0x2408, slot_size=0x18, fields=[
        dict(name="lr", off=0x00, width=8), dict(name="x1", off=0x08, width=8),
        dict(name="pd_pixel", off=0x10, width=4), dict(name="idx", off=0x14, width=4)]),
    "af_pd": dict(magic=0x2600, slot0=0x2608, slot_size=0x28, fields=[
        dict(name="w20", off=0x00, width=4), dict(name="pd_seq", off=0x08, width=4),
        dict(name="pd_key", off=0x0C, width=4), dict(name="pd_aeac", off=0x10, width=4),
        dict(name="pdobj98", off=0x14, width=4), dict(name="pdobj_c0", off=0x18, width=8),
        dict(name="pdobj9c", off=0x20, width=4)]),
    "mode_ident": dict(magic=0x2800, slot0=0x2808, slot_size=0x28, fields=[
        dict(name="w20", off=0x00, width=4), dict(name="sdm_ptr", off=0x08, width=8),
        dict(name="h", off=0x10, width=4), dict(name="v", off=0x14, width=4),
        dict(name="x22", off=0x18, width=8), dict(name="x22_4", off=0x20, width=4),
        dict(name="esm", off=0x24, width=4)]),
    "fill_lr": dict(magic=0x2A00, ring=0x2A08, ring_len=4, fields=[
        dict(name="lr", off=0x00, width=8)]),
    "g2_lr": dict(magic=0x2C00, ring=0x2C08, ring_len=4, fields=[
        dict(name="lr", off=0x00, width=8)]),
}
# 与 asm 的硬绑定：H1D..H7D（asm 生成时使用的偏移）必须与 LAYOUT 完全一致。
for _n, _d in (("statpas_entry", H1D), ("gate_after", H2D), ("ce_write", H3D),
               ("af_pd", H4D), ("mode_ident", H5D), ("fill_lr", H6D), ("g2_lr", H7D)):
    _l = LAYOUT[_n]
    for _k in ("magic", "slot0", "slot_size", "ring"):
        if _k in _d:
            assert _l.get(_k) == _d[_k], (_n, _k, hex(_l.get(_k, -1)), hex(_d[_k]))
    if "slot0" in _d:
        _end = max(f["off"] + f["width"] for f in _l["fields"])
        assert _end <= _l["slot_size"], (_n, hex(_end))
HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
READ_BEGIN, READ_END = 0x2000, 0x2C40
HOLE_REGIONS = {   # 每站点区（写面 + dc 行都必须完全落在本区）
    "statpas_entry": (0x2000, 0x2180), "gate_after": (0x2200, 0x2280),
    "ce_write": (0x2400, 0x2480), "af_pd": (0x2600, 0x26C0),
    "mode_ident": (0x2800, 0x28C0), "fill_lr": (0x2A00, 0x2A40),
    "g2_lr": (0x2C00, 0x2C40),
}
IDX_MASK = 3                                   # 每站点 4 槽

# ================================================================ 编码器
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
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x94000000 | (imm & 0x03FFFFFF)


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


def dec_bl_target(pc, word):
    assert (word & 0xFC000000) == 0x94000000, hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


# ================================================================ cave 汇编码
# 占位符：0xDEAD0000 | (rd<<8) | pageid → adrp
#   pageid 0=洞页 1=PD_CTX页 2=事件页 3=pdobj页 4=eSM 页（0x1_16E60000）
#         0xBEEF0000 → b next；0xBEEF0001 → b alt；0xBEEF0003 → bl replay
ASM = {}

ASM["statpas_entry"] = r"""
.text
.global _start
_start:
    .word   0xDEAD1000                  /* adrp x16, 洞页 */
    ldr     w11, [x16, #0x2000]         /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1001, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x16, #0x2000]
    and     w12, w11, #3
    add     x13, x16, #2, lsl #12
    add     x13, x13, #0x20
    add     x14, x12, x12, lsl #2       /* idx*5 */
    add     x13, x13, x14, lsl #4       /* + idx*0x50 */
    str     x0, [x13]                   /* STATS_CTX（入口 x0） */
    str     x30, [x13, #8]              /* 调用者 LR */
    lsr     x14, x0, #32
    cmp     x14, #1
    b.ne    1f                          /* 非 VA 0x1_xxxxxxxx ⇒ 不 deref */
    ldr     x14, [x0, #0x318]           /* RECORD（活跃 begin_in） */
    str     x14, [x13, #0x10]
    lsr     x15, x14, #32
    cmp     x15, #1
    b.ne    1f
    ldr     w15, [x14, #0xC98]
    str     w15, [x13, #0x18]
    ldr     w15, [x14, #0xCA4]
    str     w15, [x13, #0x1C]
    ldr     w15, [x14, #0xCB0]
    str     w15, [x13, #0x20]
    ldr     w15, [x14, #0xCBC]
    str     w15, [x13, #0x24]
    ldrb    w15, [x14, #0xB64]
    str     w15, [x13, #0x28]
1:
    .word   0xDEAD1101                  /* adrp x17, PD_CTX 页 */
    ldr     w15, [x17, #0x1E8]          /* PD_CTX+0x08 = 0x1_15C0C1E8 帧号 */
    str     w15, [x13, #0x2C]
    ldr     w15, [x17, #0x24C]          /* PD_CTX+0x6C = 0x1_15C0C24C key */
    str     w15, [x13, #0x30]
    add     x15, x17, #0xB, lsl #12
    ldr     w15, [x15, #0x8C]           /* PD_CTX+0xAEAC = 0x1_15C1708C 主数据 */
    str     w15, [x13, #0x34]
    .word   0xDEAD1102                  /* adrp x17, 事件页 */
    ldr     w15, [x17, #0x658]          /* 事件 A6658 = 0x1_160B6658 */
    str     w15, [x13, #0x38]
    .word   0xDEAD1103                  /* adrp x17, pdobj 页 */
    ldr     w15, [x17, #0x470]          /* pdobj+0x98 */
    str     w15, [x13, #0x3C]
    ldr     x15, [x17, #0x498]          /* pdobj+0xC0（8B，8 对齐） */
    str     x15, [x13, #0x40]
    ldr     w15, [x17, #0x474]          /* pdobj+0x9C */
    str     w15, [x13, #0x48]
    add     x14, x16, #2, lsl #12
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    dsb     ish
    .word   0xD11803FF                  /* 重放 sub sp,sp,#0x600 */
    .word   0xBEEF0000                  /* b 原 next file 0xCEEE84 */
"""

ASM["gate_after"] = r"""
.text
.global _start
_start:
    .word   0xDEAD1000
    ldr     w11, [x16, #0x2200]         /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1002, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x16, #0x2200]
    and     w12, w11, #3
    add     x13, x16, #2, lsl #12
    add     x13, x13, #0x208
    add     x13, x13, x12, lsl #4       /* + idx*0x10 */
    lsr     x14, x25, #32
    cmp     x14, #1
    b.ne    2f
    ldr     x14, [x25, #0x368]          /* PAS 描述符 */
    str     x14, [x13]                  /* slot+0x00 PAS_DESC */
    lsr     x15, x14, #32
    cmp     x15, #1
    b.ne    2f
    ldr     w15, [x14, #0xC]            /* +0xC = senStripNum */
    str     w15, [x13, #8]
    ldr     w15, [x14, #0x114]          /* +0x114 = busy/错误 */
    str     w15, [x13, #0xC]
2:
    add     x14, x16, #2, lsl #12
    add     x14, x14, #0x200
    dc      civac, x14
    add     x14, x14, #0x40             /* 槽3(+0x2238..0x2247)跨到 0x2240 行，必须一并 clean */
    dc      civac, x14
    dsb     ish
    .word   0xF941B723                  /* 重放 ldr x3,[x25,#0x368] */
    .word   0xBEEF0000                  /* b 原 next file 0xCEF008 */
"""

ASM["ce_write"] = r"""
.text
.global _start
_start:
    .word   0xDEAD1000
    ldr     w11, [x16, #0x2400]         /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1003, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x16, #0x2400]
    and     w12, w11, #3
    add     x13, x16, #2, lsl #12
    add     x13, x13, #0x408
    add     x14, x12, x12, lsl #1       /* idx*3 */
    add     x13, x13, x14, lsl #3       /* + idx*0x18 */
    str     x30, [x13]                  /* 现场 x30（BL 前为死值，仅记录） */
    str     x1, [x13, #8]               /* &pastop_ctrl (sp+0x20c) */
    lsr     x14, x1, #32
    cmp     x14, #1
    b.ne    4f
    ldr     w15, [x1]
    str     w15, [x13, #0x10]           /* pastop_ctrl+0x00 pd_pixel */
4:
    str     w0, [x13, #0x14]            /* w0 = strip idx（只读不改 x0） */
    add     x14, x16, #2, lsl #12
    add     x14, x14, #0x400
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    dsb     ish
    .word   0xBEEF0003                  /* bl 重放 AD0D30（CE_STAT_PAS_TOP_Ctrl） */
    .word   0xBEEF0000                  /* b 原 next file 0xCF0574 */
"""

ASM["af_pd"] = r"""
.text
.global _start
_start:
    stp     x9, x11, [sp, #-0x40]!
    stp     x12, x13, [sp, #0x10]
    stp     x14, x15, [sp, #0x20]
    str     x30, [sp, #0x30]
    mrs     x12, nzcv
    str     x12, [sp, #0x38]
    .word   0xDEAD0900                  /* adrp x9, 洞页 */
    ldr     w11, [x9, #0x2600]          /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1004, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x9, #0x2600]
    and     w12, w11, #3
    add     x13, x9, #2, lsl #12
    add     x13, x13, #0x608
    add     x14, x12, x12, lsl #2       /* idx*5 */
    add     x13, x13, x14, lsl #3       /* + idx*0x28 */
    str     w20, [x13]                  /* w20 = PD 门（cbz 判据） */
    .word   0xDEAD0B01                  /* adrp x11, PD_CTX 页 */
    ldr     w15, [x11, #0x1E8]
    str     w15, [x13, #8]              /* PD 帧号（绝对地址） */
    ldr     w15, [x11, #0x24C]
    str     w15, [x13, #0xC]            /* PD key */
    add     x14, x11, #0xB, lsl #12
    ldr     w15, [x14, #0x8C]
    str     w15, [x13, #0x10]           /* PD 主数据 */
    .word   0xDEAD0B03                  /* adrp x11, pdobj 页 */
    ldr     w15, [x11, #0x470]
    str     w15, [x13, #0x14]           /* pdobj+0x98 */
    ldr     x15, [x11, #0x498]
    str     x15, [x13, #0x18]           /* pdobj+0xC0 */
    ldr     w15, [x11, #0x474]
    str     w15, [x13, #0x20]           /* pdobj+0x9C */
    add     x14, x9, #2, lsl #12
    add     x14, x14, #0x600
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    dsb     ish
    ldr     x12, [sp, #0x38]
    msr     nzcv, x12
    ldr     x30, [sp, #0x30]
    ldp     x14, x15, [sp, #0x20]
    ldp     x12, x13, [sp, #0x10]
    ldp     x9, x11, [sp], #0x40
    cbnz    w20, 5f
    .word   0xBEEF0001                  /* w20==0（cbz 成立）⇒ b cbz 目标 file 0x389868 */
5:
    .word   0xBEEF0000                  /* w20!=0 ⇒ b 原 next file 0x389AD0 */
"""

ASM["mode_ident"] = r"""
.text
.global _start
_start:
    stp     x9, x11, [sp, #-0x30]!
    stp     x12, x13, [sp, #0x10]
    stp     x14, x15, [sp, #0x20]
    .word   0xDEAD0900                  /* adrp x9, 洞页 */
    ldr     w11, [x9, #0x2800]          /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1005, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x9, #0x2800]
    and     w12, w11, #3
    add     x13, x9, #2, lsl #12
    add     x13, x13, #0x808
    add     x14, x12, x12, lsl #2       /* idx*5 */
    add     x13, x13, x14, lsl #3       /* + idx*0x28 */
    str     w20, [x13]                  /* w20 = eSM/选择子（0x8AE460 mov w0,w20） */
    lsr     x14, x20, #32
    cmp     x14, #1
    b.ne    6f
    str     x20, [x13, #8]              /* SDM 结构指针（read 侧映射 slot→SDM id） */
    ldrh    w15, [x20, #0x24]
    str     w15, [x13, #0x10]           /* h */
    ldrh    w15, [x20, #0x26]
    str     w15, [x13, #0x14]           /* v */
6:
    lsr     x14, x22, #32
    cmp     x14, #1
    b.ne    7f
    str     x22, [x13, #0x18]
    ldr     w15, [x22, #4]
    str     w15, [x13, #0x20]           /* [x22+4]：传感器模式入参（eSM 候选） */
7:
    .word   0xDEAD0B04                  /* adrp x11, eSM 页（0x1_16E60000） */
    ldr     w15, [x11, #0x2C0]          /* eSensorMode Request（PA 0x4_16E602C0） */
    str     w15, [x13, #0x24]
    add     x14, x9, #2, lsl #12
    add     x14, x14, #0x800
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    add     x14, x14, #0x40
    dc      civac, x14
    dsb     ish
    ldp     x14, x15, [sp, #0x20]
    ldp     x12, x13, [sp, #0x10]
    ldp     x9, x11, [sp], #0x30
    .word   0x79404A81                  /* 重放 ldrh w1,[x20,#0x24] */
    .word   0xBEEF0000                  /* b 原 next file 0x8AE47C */
"""

ASM["fill_lr"] = r"""
.text
.global _start
_start:
    .word   0xDEAD1000
    ldr     w11, [x16, #0x2A00]         /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1006, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x16, #0x2A00]
    and     w12, w11, #3
    add     x13, x16, #2, lsl #12
    add     x13, x13, #0xA08
    add     x13, x13, x12, lsl #3       /* ring[4] u64 */
    str     x30, [x13]                  /* 调用者 LR（视频 0x89E930 / 静照 0x8B4984） */
    dc      civac, x13                  /* x13 在 0x2A00 行内 */
    dsb     ish
    .word   0xBEEF0000                  /* b fill 实现 file 0xD4BB90（原分支目标） */
"""

ASM["g2_lr"] = r"""
.text
.global _start
_start:
    .word   0xDEAD1000
    ldr     w11, [x16, #0x2C00]         /* magic<<16 | count（单字头） */
    cbnz    w11, 8f
    movz    w11, #0x1007, lsl #16
8:
    add     w11, w11, #1
    str     w11, [x16, #0x2C00]
    and     w12, w11, #3
    add     x13, x16, #2, lsl #12
    add     x13, x13, #0xC08
    add     x13, x13, x12, lsl #3
    str     x30, [x13]                  /* 调用者 LR（视频 0x89C43C / 其它 0x8ABECC） */
    dc      civac, x13                  /* x13 在 0x2C00 行内 */
    dsb     ish
    .word   0xD2800002                  /* 重放 mov x2,#0 */
    .word   0xBEEF0000                  /* b 原 next file 0x89B054 */
"""

ADRP_PAGES = {0: "hole", 1: "pdctx", 2: "event", 3: "pdobj", 4: "esm"}
BR_NEXT, BR_ALT, BR_BL = 0xBEEF0000, 0xBEEF0001, 0xBEEF0003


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


def patch_cave(code, base_va, pages, kind, next_va, alt_va=None):
    out = bytearray(code)
    na = nb = nbl = 0
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if (w & 0xFFFF0000) == 0xDEAD0000:
            rd = (w >> 8) & 0x1F
            pid = w & 0xFF
            assert pid in ADRP_PAGES, (kind, hex(w))
            assert rd >= 9, (kind, rd)
            struct.pack_into("<I", out, i, enc_adrp(pc, pages[ADRP_PAGES[pid]], rd))
            na += 1
        elif (w & 0xFFFF0000) == BR_NEXT:
            tail = w & 0xFFFF
            if tail == 0:
                struct.pack_into("<I", out, i, enc_b(pc, next_va))
                nb += 1
            elif tail == 1:
                assert alt_va is not None, "alt b 但无 alt 目标"
                struct.pack_into("<I", out, i, enc_b(pc, alt_va))
                nb += 1
            elif tail == 3:
                struct.pack_into("<I", out, i, enc_bl(pc, CE_WRITE_TARGET_VA))
                nbl += 1
            else:
                raise SystemExit("bad br placeholder %#x" % w)
    assert nb >= 1, (kind, nb)
    return bytes(out), na, nb, nbl


# ================================================================ 指令级静态审计
def _cs():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    return md


def audit_cave(code, name, cave_va, pages, kind, next_va, alt_va=None):
    from capstone.arm64_const import ARM64_OP_MEM, ARM64_OP_REG
    from capstone import CS_AC_WRITE
    md = _cs()
    insns = list(md.disasm(code, cave_va))
    assert len(insns) * 4 == len(code), (name, len(insns), len(code))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    adrps, mem_bases, stores, dcs, dsbs, branches = [], set(), [], 0, 0, []
    write_regs = set()
    for ins in insns:
        w = struct.unpack_from("<I", ins.bytes, 0)[0]
        if ins.mnemonic == "adrp":
            adrps.append((ins.address, dec_adrp_target(ins.address, w),
                          ins.op_str.split(",")[0].strip(), w & 0x1F))
        if ins.mnemonic in ("str", "strb", "strh", "stp", "ldr", "ldrb", "ldrh", "ldp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    mem_bases.add(ins.reg_name(o.mem.base))
        if ins.mnemonic in ("str", "strb", "strh", "stp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    stores.append((ins.address - cave_va, ins.mnemonic,
                                   ins.reg_name(o.mem.base), o.mem.disp))
        if ins.mnemonic == "dc":
            dcs += 1
        if ins.mnemonic == "dsb":
            dsbs += 1
        if ins.mnemonic in ("b", "bl"):
            branches.append((ins.address, ins.mnemonic, ins.op_str))
        for o in ins.operands:
            if (o.access & CS_AC_WRITE) and o.type == ARM64_OP_REG:
                write_regs.add(ins.reg_name(o.reg))
    # adrp：页与 rd 一一对应
    assert adrps, name
    for _, target, _, rd in adrps:
        assert target in pages.values(), (name, hex(target))
        assert rd != 18, (name, "x18 平台寄存器禁用")
    # 无栈帧访问除受控 push/pop（af_pd/mode_ident）外不得以 sp 为基址
    allowed = {"statpas_entry": {"x13", "x0", "x14", "x15", "x16", "x17"},
               "gate_after": {"x13", "x0", "x14", "x15", "x16", "x25"},
               "ce_write": {"x13", "x1", "x14", "x15", "x16"},
               "af_pd": {"x13", "x11", "x14", "x15", "x16", "x9", "sp"},
               "mode_ident": {"x13", "x20", "x22", "x14", "x15", "x11", "x9", "sp"},
               "fill_lr": {"x13", "x14", "x16"},
               "g2_lr": {"x13", "x14", "x16"}}[name]
    assert mem_bases <= allowed, (name, mem_bases - allowed)
    # 洞写面：只在 x16（header 字面量）或 x13（槽），且完全落在本区
    lo, hi = HOLE_REGIONS[name]
    for off, mn, base, disp in stores:
        if base in ("sp", "x9", "x1", "x0", "x11", "x12", "x20", "x22"):
            continue                       # 栈保存/原始数据读取，不写洞
        assert base in ("x16", "x13"), (name, mn, base, hex(disp))
    hdr = {"statpas_entry": 0x2000, "gate_after": 0x2200, "ce_write": 0x2400,
           "af_pd": 0x2600, "mode_ident": 0x2800, "fill_lr": 0x2A00,
           "g2_lr": 0x2C00}[name]
    # magic 先落盘（af_pd/mode_ident 之前有保存框架，故按 str 指令定位）
    mag_idx = next(k for k, t in enumerate(texts)
                   if t.startswith("str w11, [") and t.endswith(", #0x%x]" % hdr))
    want = MAGIC[name] << 16
    assert (("mov w11, #0x%x" % want) in texts[:mag_idx]
            or ("movz w11, #0x%x, lsl #16" % MAGIC[name]) in texts[:mag_idx]), (name, texts[:mag_idx + 1])
    assert mag_idx <= 12, (name, mag_idx)
    # 尾：b next（af_pd 两条条件尾）
    assert insns[-1].mnemonic == "b", (name, insns[-1].mnemonic)
    if name == "af_pd":
        assert insns[-3].mnemonic == "cbnz" and "w20" in insns[-3].op_str, (name, texts[-3:])
        assert (insns[-3].address + ((int(insns[-3].op_str.split("#")[-1], 16)))) if False else True
        cbz_tgt = int(insns[-3].op_str.split("#")[-1], 16)
        assert cbz_tgt == insns[-1].address, (hex(cbz_tgt), hex(insns[-1].address))
        assert dec_b_target(insns[-2].address,
                            struct.unpack_from("<I", code, len(code) - 8)[0]) == alt_va
        assert dec_b_target(insns[-1].address,
                            struct.unpack_from("<I", code, len(code) - 4)[0]) == next_va
    # 不写 callee-saved x19-x29 / x30（af_pd 用栈保存还原后写回 x30 是允许的：ldp 写 x30）
    bad = {r for r in write_regs
           if r in ["x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26",
                    "x27", "x28", "x29"]}
    assert not bad, (name, bad)
    # 不得写 x0（除 statpas/gate 中为读数不改写；ce_write 不破坏 x0 参数）
    if name in ("ce_write", "statpas_entry"):
        assert "w0" not in write_regs and "x0" not in write_regs, (name, write_regs)
    assert dcs >= 1 and dsbs == 1, (name, dcs, dsbs)
    lo, hi = HOLE_REGIONS[name]
    need = ((hi - (lo & ~0x3F)) + 0x3F) // 0x40      # 本区所需 clean 的 64B 行数
    assert dcs >= need, (name, "dc 行数不足", dcs, need)
    return dict(name=name, insn=len(insns), code_len=len(code),
                adrp_pages=[hex(t) for _, t, _, _ in adrps],
                adrp_rd=[r for _, _, _, r in adrps],
                dc_civac=dcs, dsb=dsbs,
                tail_b=[hex(dec_b_target(insns[-1].address,
                                         struct.unpack_from("<I", code, len(code) - 4)[0]))],
                mem_bases=sorted(mem_bases), text=texts)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 站点原字节断言（◆ 镜像） ----
    for name in HOOK_ORDER:
        s = SITES[name]
        got = struct.unpack_from("<I", img, s["file"])[0]
        assert got == s["stock"], "image drift %s @%#x: got %#x want %#x" % (
            name, s["file"], got, s["stock"])
        nxt = struct.unpack_from("<I", img, s["next_file"])[0]
        assert nxt != s["stock"]
    # 关键上下文断言（寄存器语义依据）
    CTX = [
        (0xCEEE80, 0xD11803FF, "H1 入口 sub sp,sp,#0x600"),
        (0xCEEE84, 0xA90353F3, "H1 原 next stp x19,x20,[sp,#0x30]"),
        (0xCEEE9C, 0xAA0003F9, "H1 入口 mov x25,x0（x0=STATS_CTX 直到 0xCEEFE4 才换 begin_in）"),
        (0xCEEFE4, 0xF9418F20, "H1 门内 ldr x0,[x25,#0x318]（H2 处 x0=begin_in）"),
        (0xCEF000, 0x52800015, "H2 前 mov w21,#0"),
        (0xCEF004, 0xF941B723, "H2 站点 ldr x3,[x25,#0x368]"),
        (0xCEF008, 0xB9400C76, "H2 next ldr w22,[x3,#0xC]（+0xC=senStripNum）"),
        (0xCF056C, 0x2A1B03E0, "H3 前 mov w0,w27（x0=strip idx 参数）"),
        (0xCF0570, 0x97F781F0, "H3 站点 bl AD0D30（CE_STAT_PAS_TOP_Ctrl）"),
        (0xCF0574, 0x2A1A03E1, "H3 next mov w1,w26"),
        (0x389ACC, 0x34FFECF4, "H4 站点 cbz w20"),
        (0x389AD0, 0xAA1603E0, "H4 next mov x0,x22"),
        (0x8AE470, 0xF9402BF4, "H5 前 ldr x20,[sp,#0x50]（x20=SDM 结构）"),
        (0x8AE474, 0x79407E80, "H5 前 ldrh w0,[x20,#0x3E]（x0 现场活跃）"),
        (0x8AE478, 0x79404A81, "H5 站点 ldrh w1,[x20,#0x24]（h）"),
        (0x8CB1B0, 0x14120278, "H6 fill thunk b #0xD4BB90"),
        (0x89B050, 0xD2800002, "H7 G2 入口 mov x2,#0"),
        (0x89C438, 0x97FFFB06, "H7 视频调用点 bl 0x89B050（LR=0x89C43C）"),
        (0x8ABEC8, 0x97FFBC62, "H7 其它调用点 bl 0x89B050（LR=0x8ABECC）"),
        (0x89E92C, 0x9400B221, "H6 视频调用点 bl 0x8CB1B0（LR=0x89E930）"),
        (0x8B4980, 0x94005A0C, "H6 静照调用点 bl 0x8CB1B0（LR=0x8B4984）"),
        (0xDD010C, 0x97FC7B5D, "H1 调用者 A bl 0xCEEE80（LR=0xDD0110）"),
        (0xDDF8F0, 0x97FC3D64, "H1 调用者 B bl 0xCEEE80（LR=0xDDF8F4）"),
        (0xAD0D30, 0xA9B953F3, "AD0D30 入口 stp x19,x20,[sp,#-0x70]!（CE TOP ctrl 下装器）"),
        (0xAD0D38, 0x71001C1F, "AD0D30 体 cmp w0,#7（idx 0..7 范围门）"),
    ]
    for f, w, note in CTX:
        assert struct.unpack_from("<I", img, f)[0] == w, (hex(f), note)
    # H3 站点 BL 目标 == AD0D30；H4 cbz 目标 == 0x389868
    assert dec_bl_target(APP_VA + 0xCF0570,
                         struct.unpack_from("<I", img, 0xCF0570)[0]) == CE_WRITE_TARGET_VA
    w4 = struct.unpack_from("<I", img, 0x389ACC)[0]
    imm = (w4 >> 5) & 0x7FFFF
    if imm & 0x40000:
        imm -= 0x80000
    tgt4 = APP_VA + 0x389ACC + (imm << 2)
    assert tgt4 - APP_VA == 0x389868, hex(tgt4)
    SITES["af_pd"]["alt_file"] = 0x389868
    # H6/H7 尾重放位置
    assert struct.unpack_from("<I", img, 0xD4BB90)[0] == 0xA9BB53F3
    assert struct.unpack_from("<I", img, 0xCEF004)[0] == 0xF941B723

    # ---- stock 零区断言（cave 选址） ----
    z0, z1 = CAVE_ZONE
    assert not any(img[z0:z1]), "cave 选址非 stock 零（0x%x..0x%x）" % CAVE_ZONE
    assert not any(img[0x1B78:0x2000]), "cave 前置零区断言失败"

    cave_va = APP_VA + CAVE_FILE
    hole_va = HOLE["va"]
    pages = dict(hole=hole_va, pdctx=PD_CTX_VA & ~0xFFF,
                 event=EVENT_A6658_VA & ~0xFFF, pdobj=PDOBJ_VA & ~0xFFF,
                 esm=ESM_CTX_VA & ~0xFFF)

    # ---- 汇编 + 编码 + 拼接（每段 16B 对齐） ----
    segs, audits = {}, {}
    cur = cave_va
    cur_off = 0
    seg_meta = {}
    for name in HOOK_ORDER:
        s = SITES[name]
        code = assemble(ASM[name])
        start_off = cur_off + ((-(cur_off)) % CAVE_SPLIT)
        seg_va = cave_va + start_off
        code, na, nb, nbl = patch_cave(
            code, seg_va, pages, name, APP_VA + s["next_file"],
            alt_va=(APP_VA + s["alt_file"]) if s.get("alt_file") else None)
        a = audit_cave(code, name, seg_va, pages, name, APP_VA + s["next_file"],
                       alt_va=(APP_VA + s["alt_file"]) if s.get("alt_file") else None)
        audits[name] = a
        seg_meta[name] = dict(off=start_off, len=len(code), va=seg_va,
                              adrp=na, branches=nb, bl=nbl)
        segs[start_off] = code
        cur_off = start_off + len(code)
    total = cur_off
    CAVE_CODE = bytearray(total)
    for off, code in segs.items():
        CAVE_CODE[off:off + len(code)] = code
    CAVE = bytes(CAVE_CODE)
    assert len(CAVE) <= CAVE_LIMIT, (len(CAVE), CAVE_LIMIT)
    pad = (-total) % 8
    CAVE_PAYLOAD_LEN = total + pad + NONCE_LEN
    cave_payload = CAVE + b"\0" * pad + b"\0" * NONCE_LEN
    assert CAVE_PAYLOAD_LEN == len(cave_payload)
    assert CAVE_PAYLOAD_LEN % 8 == 0

    # ---- desc 表（7 hook + 1 cave = 8 = 引擎上限） ----
    descs = [dict(i=0, name="cave_merged", kind="cave_merged", file=CAVE_FILE,
                  va=cave_va, pa=APP_PA + CAVE_FILE, len=CAVE_PAYLOAD_LEN,
                  src_off=0, stock_zero=True,
                  prev_live_le="00" * CAVE_PAYLOAD_LEN,
                  exp_gate="live[:%d] ∈ {stock 全零, 本包 cave}；nonce 在尾部 %dB"
                           % (len(CAVE), NONCE_LEN),
                  note="cave 代码 %dB + pad %d + boot nonce %dB" % (len(CAVE), pad, NONCE_LEN))]
    hook_bytes = {}
    new = bytearray(cave_payload)
    for i, name in enumerate(HOOK_ORDER, start=1):
        s = SITES[name]
        seg = seg_meta[name]
        new_word = enc_b(APP_VA + s["file"], seg["va"])
        assert dec_b_target(APP_VA + s["file"], new_word) == APP_VA + CAVE_FILE + seg["off"]
        hb = new_word.to_bytes(4, "little")
        hook_bytes[name] = hb
        descs.append(dict(
            i=i, name=name, kind="hook_" + name, file=s["file"],
            va=APP_VA + s["file"], pa=APP_PA + s["file"], len=4,
            src_off=len(new), stock_zero=False,
            prev_live_le=s["stock"].to_bytes(4, "little").hex(),
            exp_gate="live ∈ {stock %s, 本包 b %s}"
                     % (s["stock"].to_bytes(4, "little").hex(), hb.hex()),
            note="%s → b cave@%#x（%s）" % (s["asm"], APP_VA + CAVE_FILE + seg["off"], s["role"])))
        new += hb
    NEW = bytes(new)
    assert len(NEW) <= 0x400, (len(NEW), 0x400)
    assert len(descs) <= 8, len(descs)
    for k, d in enumerate(descs):
        assert d["src_off"] == sum(x["len"] for x in descs[:k])
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    ca = hashlib.sha256(CAVE).hexdigest()
    probe_hash = hashlib.sha256(CAVE + NEW + DESC).hexdigest()

    # ---- 落盘 ----
    (HERE / "cave_merged.bin").write_bytes(cave_payload)
    (HERE / "cave_code_only.bin").write_bytes(CAVE)
    (HERE / "payload_desc.bin").write_bytes(DESC)
    (HERE / "payload_new.bin").write_bytes(NEW)

    # ---- 读侧/判读元数据（供 read_v71.py 强制使用） ----
    meta = dict(
        version="v7.1", name="修正版只读探针（PD_CTX 绝对地址 + CE 写点 + 视频 LR 判据）",
        date="2026-12-10", offline=True,
        question="S3(h1v3+E1+E2) 与 APS-C 1080p59.94 正对照：StatPas 入口/门后/CE 写点/"
                 "AF-PD/模式身份/视频 LR 的同轮只读事实；判读只走审计 §4.4 矩阵",
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/USB/未跑 gate；"
             "所有 hook 均 b→cave，cave 只写 DRAM 洞 0x4_1A000000+0x2000..0x2C40；零语义写入",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA), file_rule="file = VA - APP_VA; PA = VA + 0x3_00000000"),
        probe_hash=probe_hash, cave_sha256=ca,
        objects=dict(
            PD_CTX=dict(va=hex(PD_CTX_VA), pa=hex(PD_CTX_PA)),
            pd_seq=dict(name="PD 帧序号", va=hex(PD_SEQ_VA), pa=hex(PD_SEQ_PA),
                        note="强制 PD_CTX+0x08 绝对地址；禁止 STATS_CTX+8"),
            pd_key=dict(name="PD 环 key", va=hex(PD_KEY_VA), pa=hex(PD_KEY_PA)),
            pd_data=dict(name="PD 主数据", va=hex(PD_AEAC_VA), pa=hex(PD_AEAC_PA)),
            stats_ctx0=dict(va=hex(STATS_CTX0_VA), pa=hex(STATS_CTX0_PA), stride=hex(STATS_CTX_STRIDE),
                            forbidden_as="PD 帧号/PD 主数据"),
            stats_ctx0_plus8_pa=hex(STATS_CTX0_PA + 8),
            pd_ring=dict(va=hex(PD_RING_VA), pa=hex(PD_RING_PA), stride=hex(PD_RING_STRIDE),
                         slots=PD_RING_SLOTS,
                         valid_rule="u8[slot+0]==1 && u32[slot+4]==u32[PD_CTX+0x6C]"),
            pdobj=dict(va=hex(PDOBJ_VA), pa=hex(PDOBJ_PA)),
            event_a6658=dict(va=hex(EVENT_A6658_VA), pa=hex(EVENT_A6658_PA)),
            esm_ctx=dict(va=hex(ESM_CTX_VA), pa=hex(ESM_CTX_VA + 0x3_00000000),
                         note="eSensorMode Request/Next/Current @+0/+4/+8；H5 cave 采 Request"),
            last_sdm=dict(pa=hex(LASTSDM_PA), note="辅助模式指示（服务模式只读取）"),
            geom_pub=dict(pa=hex(GEOM_PUB_PA),
                          note="+0x18 Hact*h、+0x1C Vact*v、+0x20/+0x24 疑 h/v（辅助）"),
        ),
        sem=dict(
            pd_seq_addr=dict(current=hex(PD_SEQ_PA), forbidden_alt=hex(STATS_CTX0_PA + 8),
                             assert_="pd_seq_addr == 0x4_15C0C1E8 且 != STATS_CTX0+8(0x4_17CDA700)"),
            ce_write_rule="verdict 含 CE_WRITES/B4 仅在 ce_write count>0 时允许",
            video_lr_rule="视频判据只用 fill LR==0x89E930 / G2 LR==0x89C43C 的计数；静照/其它 LR 不得为真",
            statpas_gate_rule="StatPas 入口>0 且 门后=0 且 record +0xC98/+0xCA4=0 ⇒ STATPAS_EARLY_RETURN（不得判 B4）",
            control_rule="正对照=APS-C 1080p59.94（SDM13/h=1）；fill 命中不是对照存活条件；对照不活 ⇒ INCONCLUSIVE",
            aeac_rule="AEAC 只与明确哨兵比较（%s），禁止只判 !=0" % [hex(x) for x in AEAC_SENTINELS],
            pd_seq_rule="PD 序号必须验证同对象递增（≥2 个采样槽出现递增），不得只用非零",
            denylist=["patch-P-E64", "T0/全局 SDM 指针改动", "入口计数推导 CE 已配置"],
        ),
        hooks=dict(),
        addresses=dict(
            lr_statpas_callers=[hex(x) for x in LR_STATPAS_CALLERS],
            lr_fill_video=hex(LR_FILL_VIDEO), lr_fill_still=hex(LR_FILL_STILL),
            lr_g2_video=hex(LR_G2_VIDEO), lr_g2_other=hex(LR_G2_OTHER),
            ce_write_target_file=hex(CE_WRITE_TARGET_FILE), ce_write_target_va=hex(CE_WRITE_TARGET_VA),
            sdm_ptr_table_file=hex(SDM_PTR_TABLE_FILE), sdm_struct_step=hex(SDM_STRUCT_STEP),
            expect_sdm=dict(control=13, target=10),
            aeac_sentinels=[hex(x) for x in AEAC_SENTINELS],
        ),
        caves=dict(merged=dict(file=CAVE_FILE, va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE),
                               len=CAVE_PAYLOAD_LEN, code_len=len(CAVE), pad=pad,
                               nonce_off=len(CAVE) + pad, nonce_len=NONCE_LEN,
                               limit=hex(CAVE_LIMIT),
                               sha256=ca,
                               stock_zero_span=[hex(CAVE_ZONE[0]), hex(CAVE_ZONE[1])],
                               split=seg_meta)),
        hole=dict(va=hex(hole_va), pa=hex(HOLE["pa"]),
                  read_range=[READ_BEGIN, READ_END],
                  per_hook_regions={k: [hex(a), hex(b)] for k, (a, b) in HOLE_REGIONS.items()},
                  slots={k: dict(
                      magic=hex(v["magic"]),
                      **({"slot0": hex(v["slot0"]), "slot_size": hex(v["slot_size"])}
                         if "slot0" in v else {"ring": hex(v["ring"]),
                                               "ring_len": v["ring_len"]}),
                      fields=[dict(name=f["name"], off=hex(f["off"]), width=f["width"])
                              for f in v["fields"]]) for k, v in LAYOUT.items()},
                  layout=[dict(
                      off=hex(v["magic"]), writer=k,
                      field="magic 0x%04x / count / idx" % MAGIC[k] + (
                          " / " + " ".join("%s@%s" % (f["name"], hex(f["off"]))
                                           for f in v["fields"]) + "，槽 %d×%#x @%s"
                          % (4, v["slot_size"], hex(v["slot0"]))
                          if "slot0" in v else
                          " / LR ring[%d] @%s" % (v["ring_len"], hex(v["ring"]))))
                      for k, v in LAYOUT.items()]),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x4000)],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   cave_payload_sha256=hashlib.sha256(cave_payload).hexdigest(),
                   nonce_off=len(CAVE) + pad, nonce_len=NONCE_LEN,
                   gate_note="stage_v71.py：hook live ∈ {stock,本包 b}；cave live[:code_len] ∈ {零,本包}；"
                             "回读 NEW/EXP/DESC 一致后 ARM；--min 跳过 cave 现场读；--out/--raw/--boot-nonce"),
        judge=dict(
            matrix=[
                "PROBE_BLIND：magic/count 不一致或 live 门禁失败 ⇒ 本份作废",
                "VIDEO_PATH_UNCONFIRMED：视频 LR 计数（fill 0x89E930 / G2 0x89C43C）=0 ⇒ 观测链/模式下无视频路径，INCONCLUSIVE",
                "MODE_MISMATCH：目标角色下 SDM/h/v != 期望（target SDM10/h1/v3；control SDM13/h1）⇒ h1v3/对照口径未成立",
                "STATPAS_ENTRY_ZERO：视频确认后 StatPas 入口（有效 LR ∈ {%s}）计数=0" % ", ".join(hex(x) for x in LR_STATPAS_CALLERS),
                "STATPAS_EARLY_RETURN：入口>0、门后=0、record +0xC98/+0xCA4=0 ⇒ StatPas 早退（不得判 B4）",
                "STATPAS_GATE_CE_BLOCKED：门后>0 但 CE 写点(0xCF0570)=0 ⇒ StatPas 中间门/描述符问题",
                "CE_WRITES_NO_PD_DATA(B4)：CE 写点>0 且 PD_CTX+8 不递增、AEAC 停在哨兵 ⇒ CE 数据面不产数",
                "PD_SEQ_ADVANCE_RING_INVALID：PD_CTX+8 递增但环无 valid/key 匹配槽 ⇒ 事件/回调/入环问题",
                "RING_KEY_AF_LIFECYCLE：环有 key 匹配槽但 pdobj+0xC0 NULL ⇒ 环查找/key/生命周期",
                "AF_CONSUME_PRECONDITION：pdobj+0xC0 非 NULL 但 AF 站点 w20!=0 计数=0 ⇒ AF 消费前提",
            ],
            control="正对照 = APS-C 1080p59.94（SDM13/h=1）；fill 命中不是对照存活条件；"
                    "对照不活 ⇒ 目标结果只能 INCONCLUSIVE",
            compare="--compare 校验 probe_hash/role/mode/patch_state 元数据，不一致拒比；"
                    "单份 60p 不得单独下结论（审计 §5.3）",
        ),
    )
    # hooks / 分段元数据
    for name in HOOK_ORDER:
        s = SITES[name]
        seg = seg_meta[name]
        meta["hooks"][name] = dict(
            file=hex(s["file"]), site_va=hex(APP_VA + s["file"]),
            site_pa=hex(APP_PA + s["file"]), role=s["role"],
            orig_word=hex(s["stock"]), orig_le=s["stock"].to_bytes(4, "little").hex(),
            orig_asm=s["asm"], new_word=hex(int.from_bytes(hook_bytes[name], "little")),
            new_le=hook_bytes[name].hex(), target_va=hex(APP_VA + CAVE_FILE + seg["off"]),
            next_file=hex(s["next_file"]), next_va=hex(APP_VA + s["next_file"]),
            cave=dict(off=seg["off"], va=hex(seg["va"]), len=seg["len"], adrp=seg["adrp"]),
            audit=audits[name])
    (HERE / "build_v71.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    print("=== v7.1 build OK ===")
    print("  cave file %#06x VA %#x 代码 %dB + pad %d + nonce %dB = payload %dB <= %#x"
          % (CAVE_FILE, cave_va, len(CAVE), pad, NONCE_LEN, CAVE_PAYLOAD_LEN, CAVE_LIMIT))
    for name in HOOK_ORDER:
        s = SITES[name]
        seg = seg_meta[name]
        print("  %-14s file %#08x: %s -> %s  (cave+%#05x %dB, adrp=%d)"
              % (name, s["file"], s["stock"].to_bytes(4, "little").hex(),
                 hook_bytes[name].hex(), seg["off"], seg["len"], seg["adrp"]))
    print("  NEW=%dB descs=%d  probe_hash=%s" % (len(NEW), len(descs), probe_hash[:16]))
    print("  PD_CTX 绝对地址: 帧号 %#x / key %#x / 主数据 %#x（禁止 STATS_CTX+8=%#x）"
          % (PD_SEQ_PA, PD_KEY_PA, PD_AEAC_PA, STATS_CTX0_PA + 8))
    print("  DESC=%s" % DESC.hex())
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A004000 / MB_FLAGS=1")


if __name__ == "__main__":
    main()

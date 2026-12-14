#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v70.py -- v7.0「stock 30p 正对照 + h1v3 60p」只读对照探针构建（纯离线）

来源：analysis/540（§四.4/§五 唯一实验 + 停止条件）。本包**只有只读计数**，不改任何数据/状态：
  · 3 个 hook 均 b → 同一合并 cave（file 0x1C00，stock 全零区），cave 只写 DRAM 洞
    VA 0x1_1A000000 + 0x2000..0x2310（掉电失效）；
  · 每个计数都带 **LR / ctx 身份标签**（540 §六.3 硬要求），无路径混淆。

站点（原字节全部从 work/compress_pr_app.bin 断言；file = VA − 0x1_1CA36000）：
  H1 file 0xCEEE80 `sub sp,sp,#0x600`（Isp_common_StatPas 入口，x0=ctx、x30=调用者 LR）
     → 采 magic 0xE1E1 / count / x0(ctx) / LR / u32[x0+8]（PD 帧号）/
       u32[x0+0xAEAC]（PD 主数据哨兵）/ u32[x0+0x318] / u32[VA 0x1_160B6658]（事件 A6658）
  H2 file 0x8CB1B0 `b 0xD4BB90`（fill thunk，唯一指令；x30=调用者 LR）
     → 采 magic 0xE2E2 / count / LR ring[8] + LR 直方图 16 桶（bin=(LR>>4)&0xF）
       期望两类：视频 LR file 0x89E930（0x89E92C bl）/ 静照 LR file 0x8B4984（0x8B4980 bl）
  H3 file 0x89B050 `mov x2,#0`（G2 入口；x0=desc(sp+0x358)、x1=ctx=monitor 的 x19、x30=LR）
     → 采 magic 0xE3E3 / count / LR / x0 / x1 / u32[x1+0x3C]（ctx pas 标志 4 字节打包）
       期望 LR：视频 file 0x89C43C（call-site 0x89C438）/ 其它 file 0x8ABECC（call-site 0x8ABEC8）

包形态：1 个合并 cave desc（≤0x1C0）+ 3 个 hook desc = **4 desc**；NEW ≤ 0x400；MB_FLAGS=1。
窗0 = 0x4_10000000..0x4_30000000（cave/hook 补丁）；窗1(洞) = 0x4_1A000000..0x4_1A004000。
cave 约束：scratch 仅 x10-x17；无栈帧（H1 末尾 `sub sp` 是站点原指令重放，不是 cave 帧）；
deref(仅 x0/x1) 前 `lsr/cmp/b.ne` 范围检查（x0/x1 高 32 位必须 == 1，即 VA 0x1_xxxxxxxx）；
magic/count 先落盘 → 采样 → dc civac 覆盖 64B 行 + dsb ish（构建期静态审计 + Unicorn 验收）。

运行：.venv-mac/bin/python work/s9port/probe/v70/build_v70.py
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

CAVE_FILE = 0x1C00
CAVE_LIMIT = 0x1C0                 # 0x1C00..0x1DC0（stock 零区；避开 v6.3 0x1B80、v5.2 cave B 0x1EDC）
CAVE_ZONE = (0x1C00, 0x1DC0)
CAVE_SPLIT = 16

H1_FILE = 0xCEEE80                 # Isp_common_StatPas 入口
H1_STOCK = 0xD11803FF              # sub sp,sp,#0x600
H1_NEXT_FILE = 0xCEEE84
H1_NEXT_WORD = 0xA90353F3          # stp x19,x20,[sp,#0x30]

H2_FILE = 0x8CB1B0                 # fill thunk（单指令 b 0xD4BB90）
H2_STOCK = 0x14120278              # b #0xD4BB90
H2_TARGET_FILE = 0xD4BB90          # fill 实现
H2_TARGET_WORD = 0xA9BB53F3        # 0xD4BB90 的第一条（仅记录/核对，不重放）

H3_FILE = 0x89B050                 # G2 入口
H3_STOCK = 0xD2800002              # mov x2, #0
H3_NEXT_FILE = 0x89B054
H3_NEXT_WORD = 0x8B020023          # add x3,x1,x2

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
EVENT_VA = 0x1_160B6658            # 事件 A6658（DRAM 直采，不 hook）
EVENT_PA = 0x4_160B6658

# ---------------- 洞字段布局（槽/数组，见 json.hole.layout） ----------------
# H1: 0x2000 区（header 0x10 + 8 槽 × 0x20 = 0x110B，0x2000..0x2110）
H1D = dict(magic=0x2000, count=0x2004, idx=0x2008, slot0=0x2010, slot_size=0x20)
# H2: 0x2100 区（header @0x2120 起；LR ring[8] @0x2130；LR 直方图 16 桶 @0x2170）
H2D = dict(magic=0x2120, count=0x2124, idx=0x2128, ring=0x2130, hist=0x2170)
# H3: 0x2200 区（header @0x2200 + 8 槽 × 0x20 = 0x2310）
H3D = dict(magic=0x2200, count=0x2204, idx=0x2208, slot0=0x2210, slot_size=0x20)
MAGIC_H1, MAGIC_H2, MAGIC_H3 = 0xE1E1, 0xE2E2, 0xE3E3
IDX_MASK = 7
HOLE_READ_BEGIN = 0x2000
HOLE_READ_END = 0x2320            # 读窗 0x320；写面实测 0x2000..0x2310

# 期望 LR（file 偏移 = VA − APP_VA；LR = call-site + 4）
LR_H1_CALLERS = [0xDD010C, 0xDDF8F0]          # call-site file；期望 LR file = +4
LR_H2_VIDEO, LR_H2_STILL = 0x89E930, 0x8B4984  # LR file（call-site 0x89E92C / 0x8B4980）
LR_H3_VIDEO_CALLSITE, LR_H3_OTHER_CALLSITE = 0x89C438, 0x8ABEC8

# ---------------- 站点上下文（构建断言；◆ 镜像逐字） ----------------
CTX_H1 = [
    (0xCEEE80, 0xD11803FF, "sub sp,sp,#0x600  <- H1 hook 站点（StatPas 入口#1）"),
    (0xCEEE84, 0xA90353F3, "stp x19,x20,[sp,#0x30]  <- 原 next"),
    (0xCEEE98, 0xF90043FE, "str x30,[sp,#0x80]  （入口保存 LR ⇒ H1 的 x30 = 调用者 LR）"),
    (0xCEEE9C, 0xAA0003F9, "mov x25,x0  （x0=ctx，入口未被破坏）"),
]
CTX_H2 = [
    (0x8CB1B0, 0x14120278, "b #0xD4BB90  <- H2 hook 站点（fill thunk 唯一指令）"),
    (0x8CB1B4, 0x00000000, "padding"),
]
CTX_H3 = [
    (0x89B050, 0xD2800002, "mov x2,#0  <- H3 hook 站点（G2 入口#1）"),
    (0x89B054, 0x8B020023, "add x3,x1,x2  <- 原 next"),
    (0x89B058, 0x3940F064, "ldrb w4,[x3,#0x3c]  （ctx pas 标志 [x1+0x3C+i]）"),
]
CTX_CALLS = [
    (0x89C430, 0xAA1303E1, "mov x1,x19  （x19=ctx）"),
    (0x89C434, 0x910D63E0, "add x0,sp,#0x358  （x0=G2 desc）"),
    (0x89C438, 0x97FFFB06, "bl 0x89B050  ← G2 视频调用点（LR=0x89C43C）"),
    (0x8ABEC8, 0x97FFBC62, "bl 0x89B050  ← G2 另一调用点（LR=0x8ABECC）"),
    (0x89E92C, 0x9400B221, "bl 0x8CB1B0  ← fill 视频调用点（LR=0x89E930）"),
    (0x8B4980, 0x94005A0C, "bl 0x8CB1B0  ← fill 静照调用点（LR=0x8B4984）"),
    (0xDD010C, 0x97FC7B5D, "bl 0xCEEE80  ← StatPas 调用者 A（LR=0xDD0110）"),
    (0xDDF8F0, 0x97FC3D64, "bl 0xCEEE80  ← StatPas 调用者 B（LR=0xDDF8F4）"),
]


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


# ---------------------------------------------------------------- cave 汇编
# 约定：scratch 仅 x10-x17（x11/x12/x13/x14/x15/x16/x17）；无栈帧；deref 前范围检查。
ASM_H1 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页（build 编码） */
    movz    w11, #0xE1E1
    str     w11, [x16, #0x2000]         /* magic 最先落盘 */
    ldr     w11, [x16, #0x2004]
    add     w11, w11, #1
    str     w11, [x16, #0x2004]         /* count++ */
    and     w12, w11, #7
    str     w12, [x16, #0x2008]         /* idx = count & 7 */
    add     x14, x16, #2, lsl #12       /* x14 = 洞 + 0x2000 */
    add     x13, x14, #0x10
    add     x13, x13, x12, lsl #5       /* 槽 = 0x2010 + idx*0x20 */
    str     x0, [x13]                   /* 槽+0x00 x0(ctx) */
    str     x30, [x13, #8]              /* 槽+0x08 LR */
    lsr     x15, x0, #32
    cmp     x15, #1
    b.ne    skip                        /* deref 前范围检查：x0 必须为 VA 0x1_xxxxxxxx */
    ldr     w11, [x0, #8]
    str     w11, [x13, #0x10]           /* 槽+0x10 u32[ctx+8]（PD 帧号） */
    add     x15, x0, #0xA, lsl #12
    ldr     w11, [x15, #0xEAC]
    str     w11, [x13, #0x14]           /* 槽+0x14 u32[ctx+0xAEAC]（PD 主数据哨兵） */
    ldr     w11, [x0, #0x318]
    str     w11, [x13, #0x18]           /* 槽+0x18 u32[ctx+0x318] */
    .word   0xDEAD0111                  /* adrp x17, 事件页（build 编码） */
    ldr     w11, [x17, #0x658]
    str     w11, [x13, #0x1C]           /* 槽+0x1C u32[VA 0x1_160B6658] 事件 A6658 */
skip:
    add     x13, x16, #2, lsl #12
    dc      civac, x13                  /* 0x2000 行 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2040 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2080 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x20C0 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2100 */
    dsb     ish
    sub     sp, sp, #0x600              /* 重放站点原指令（StatPas prologue） */
    .word   0xBEEF0000                  /* b 原 next file 0xCEEE84 */
"""

ASM_H2 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页（build 编码） */
    movz    w11, #0xE2E2
    str     w11, [x16, #0x2120]         /* magic 最先落盘 */
    ldr     w11, [x16, #0x2124]
    add     w11, w11, #1
    str     w11, [x16, #0x2124]         /* count++ */
    and     w12, w11, #7
    str     w12, [x16, #0x2128]         /* idx = count & 7 */
    add     x14, x16, #2, lsl #12
    add     x14, x14, #0x100            /* x14 = 洞 + 0x2100 */
    add     x13, x14, #0x30
    add     x13, x13, x12, lsl #3
    str     x30, [x13]                  /* LR ring[8] @0x2130 */
    lsr     x11, x30, #4
    and     w11, w11, #0xF
    add     x13, x14, #0x70
    add     x13, x13, x11, lsl #2
    ldr     w11, [x13]
    add     w11, w11, #1
    str     w11, [x13]                  /* LR 直方图 bin=(LR>>4)&0xF @0x2170 */
    mov     x13, x14
    dc      civac, x13                  /* 0x2100 行 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2140 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2180 */
    dsb     ish
    .word   0xBEEF0000                  /* b fill 实现 file 0xD4BB90（原站点的分支目标） */
"""

ASM_H3 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页（build 编码） */
    movz    w11, #0xE3E3
    str     w11, [x16, #0x2200]         /* magic 最先落盘 */
    ldr     w11, [x16, #0x2204]
    add     w11, w11, #1
    str     w11, [x16, #0x2204]         /* count++ */
    and     w12, w11, #7
    str     w12, [x16, #0x2208]         /* idx = count & 7 */
    add     x14, x16, #2, lsl #12
    add     x14, x14, #0x200            /* x14 = 洞 + 0x2200 */
    add     x13, x14, #0x10
    add     x13, x13, x12, lsl #5       /* 槽 = 0x2210 + idx*0x20 */
    str     x30, [x13]                  /* 槽+0x00 LR */
    str     x0, [x13, #8]               /* 槽+0x08 x0(desc=sp+0x358) */
    str     x1, [x13, #0x10]            /* 槽+0x10 x1(ctx=x19) */
    lsr     x15, x1, #32
    cmp     x15, #1
    b.ne    skip                        /* deref 前范围检查：x1 必须为 VA 0x1_xxxxxxxx */
    ldr     w11, [x1, #0x3C]
    str     w11, [x13, #0x18]           /* 槽+0x18 u32[[x1+0x3C]..+0x3F]（ctx pas 标志 4B 打包） */
skip:
    mov     x13, x14
    dc      civac, x13                  /* 0x2200 行 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2240 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2280 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x22C0 */
    add     x13, x13, #0x40
    dc      civac, x13                  /* 0x2300（槽 7 的 flag 落在 0x2308） */
    dsb     ish
    mov     x2, #0                      /* 重放站点原指令 */
    .word   0xBEEF0000                  /* b 原 next file 0x89B054 */
"""

ADRP_HOLE = 0xDEAD0010
ADRP_EVENT = 0xDEAD0111
BR_MAGIC = 0xBEEF0000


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


def patch_cave(code, base_va, hole_va, event_va, tail_va, kind):
    """占位符 → 真实编码。adrp 占位低 5 位 = rd（16→洞页 / 17→事件页）；b 占位尾部 → tail。

    kind: h1/h3 尾部 = [重放原指令][b next]；h2 尾部 = [b 原分支目标]。
    """
    out = bytearray(code)
    na = nb = 0
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if (w & 0xFFFF0000) == 0xDEAD0000:
            rd = w & 0x1F
            if rd == 16:
                struct.pack_into("<I", out, i, enc_adrp(pc, hole_va, rd))
            elif rd == 17:
                struct.pack_into("<I", out, i, enc_adrp(pc, event_va & ~0xFFF, rd))
            else:
                raise SystemExit("bad adrp rd %d" % rd)
            na += 1
        elif (w & 0xFFFF0000) == BR_MAGIC:
            assert (w & 0xFFFF) == 0, hex(w)
            struct.pack_into("<I", out, i, enc_b(pc, tail_va))
            nb += 1
    assert na == (2 if kind == "h1" else 1), (kind, na)
    assert nb == 1, (kind, nb)
    return bytes(out)


# ---------------------------------------------------------------- 指令级静态审计
def _cs():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    return md


def audit_cave(code, cave_va, hole_va, event_va, next_va_or_target, kind):
    from capstone.arm64_const import ARM64_OP_MEM
    from capstone import CS_AC_WRITE
    md = _cs()
    insns = list(md.disasm(code, cave_va))
    assert len(insns) * 4 == len(code), (len(insns), len(code))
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
            if (o.access & CS_AC_WRITE) and o.type == 1:
                write_regs.add(ins.reg_name(o.reg))
    # adrp：h1 两个（洞页 rd16 + 事件页 rd17），其余一个（洞页 rd16）
    if kind == "h1":
        assert len(adrps) == 2, adrps
        pages = {(rd, t) for _, t, _, rd in adrps}
        assert (16, hole_va) in pages and (17, event_va & ~0xFFF) in pages, adrps
        assert [t for _, t, _, _ in adrps].count(hole_va) == 1
    else:
        assert len(adrps) == 1 and adrps[0][1] == hole_va and adrps[0][2] == "x16", adrps
    # 无栈帧：任何 ld/st 不得以 sp 为基址
    assert "sp" not in mem_bases, mem_bases
    # 写面：只有 x16（header 字面量；disp 0x2000..0x2208）或 x13（洞内 + idx*size；disp ≤ 0x1F）
    assert mem_bases <= {"x16", "x13", "x0", "x1", "x14", "x15", "x17"}, mem_bases
    for off, mn, base, disp in stores:
        assert base in ("x16", "x13"), (mn, base, hex(disp))
        if base == "x16":
            assert 0x2000 <= disp <= 0x2208 and disp % 4 == 0, hex(disp)
        else:
            assert 0 <= disp <= 0x1F, hex(disp)
    # magic 先落盘：第 2 条 = movz w11,#magic；第 3 条 = str w11,[x16,#0x2000/x2120/x2200]
    mag = {"h1": "0xe1e1", "h2": "0xe2e2", "h3": "0xe3e3"}[kind]
    assert texts[1] == "mov w11, #" + mag, texts[:3]
    assert texts[2].startswith("str w11, [x16, #0x2") and texts[2].endswith("]"), texts[:3]
    ck_off = int(texts[2].split("#")[-1].rstrip("]"), 16) - 0x2000
    assert texts[3].startswith("ldr w11, [x16, #0x2") and \
        int(texts[3].split("#")[-1].rstrip("]"), 16) - 0x2000 == ck_off + 4, texts[3:5]
    # 计数在前、采样在后：count 写点 < 第一个槽采样写点
    cnt_idx = next(k for k, t in enumerate(texts)
                   if t == "str w11, [x16, #0x%x]" % (0x2000 + ck_off + 4))
    slot_idx = next(k for k, t in enumerate(texts) if t.startswith("str x0, [x13]")
                    or t.startswith("str x30, [x13]"))
    assert cnt_idx < slot_idx, (cnt_idx, slot_idx)
    # deref 前范围检查：第一个以 x0/x1 为基址的 ldr 之前必须有 cmp #1 + b.ne
    deref_reg = "x0" if kind == "h1" else ("x1" if kind == "h3" else None)
    if deref_reg:
        first_ld = next(k for k, ins in enumerate(insns)
                        if ins.mnemonic.startswith("ldr") and any(
                            o.type == ARM64_OP_MEM and ins.reg_name(o.mem.base) == deref_reg
                            for o in ins.operands))
        assert any("cmp x15, #1" in t for t in texts[:first_ld]), texts[:first_ld]
        assert any(t.startswith("b.ne") for t in texts[:first_ld]), texts[:first_ld]
    # flush：dc civac 行对齐 + dsb ish
    assert dcs >= 3 and dsbs >= 1, (dcs, dsbs)
    for ins in insns:
        if ins.mnemonic == "dc":
            base = ins.operands[0].reg if hasattr(ins.operands[0], "reg") else None
    # 尾：h1/h3 = [重放原指令][b next]；h2 = [b 原分支目标]
    assert insns[-1].mnemonic == "b", insns[-1].mnemonic
    tail = dec_b_target(insns[-1].address, struct.unpack_from("<I", code, len(code) - 4)[0])
    assert tail == next_va_or_target, hex(tail)
    if kind in ("h1", "h3"):
        replay = {"h1": H1_STOCK, "h3": H3_STOCK}[kind]
        assert struct.unpack_from("<I", code, len(code) - 8)[0] == replay, \
            hex(struct.unpack_from("<I", code, len(code) - 8)[0])
    # 不写 x19-x29/x30；scratch 只允许 x10-x17；H1 重放 sub sp（最后两条内）
    assert not any(r in write_regs for r in
                   ["x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26", "x27",
                    "x28", "x29", "x30"]), write_regs
    allowed = {"w11", "w12", "x11", "x12", "x13", "x14", "x15", "x16", "x17",
               "w15", "w12"}
    if kind == "h1":
        allowed |= {"w0", "sp"}   # w0 不写；sp 仅重放 sub
    if kind == "h3":
        allowed |= {"w2", "x2"}   # 重放 mov x2,#0
    bad = write_regs - allowed
    assert not bad, bad
    if kind == "h1":
        assert "sp" in write_regs and texts[-2].endswith("#0x600"), write_regs
    else:
        assert "sp" not in write_regs, write_regs
    return dict(kind=kind, insn=len(insns), code_len=len(code),
                store_bases=sorted({b for _, _, b, _ in stores}),
                adrp_pages=[hex(t) for _, t, _, _ in adrps],
                adrp_rd=[r for _, _, _, r in adrps],
                dc_civac=dcs, dsb=dsbs, tail_b=hex(next_va_or_target),
                replay_word=(hex(struct.unpack_from("<I", code, len(code) - 8)[0])
                             if kind in ("h1", "h3") else None),
                mem_bases=sorted(mem_bases), write_regs=sorted(write_regs),
                text=texts)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 站点原字节断言（◆ 镜像） ----
    for f, w, note in CTX_H1 + CTX_H2 + CTX_H3 + CTX_CALLS:
        got = struct.unpack_from("<I", img, f)[0]
        assert got == w, "image drift @%#x: got %#x want %#x (%s)" % (f, got, w, note)
    for f, w in ((H1_FILE, H1_STOCK), (H2_FILE, H2_STOCK), (H3_FILE, H3_STOCK),
                 (H1_NEXT_FILE, H1_NEXT_WORD), (H3_NEXT_FILE, H3_NEXT_WORD),
                 (H2_TARGET_FILE, H2_TARGET_WORD)):
        assert struct.unpack_from("<I", img, f)[0] == w, hex(f)

    # ---- stock 零区断言（cave 选址） ----
    z0, z1 = CAVE_ZONE
    assert not any(img[z0:z1]), "cave 选址非 stock 零（0x%x..0x%x）" % CAVE_ZONE
    # 历史 cave：v6.3 0x1B80 区 / v5.2 cave B 0x1EDC ⇒ 0x1C00..0x1DC0 无冲突
    assert img[0x1B80:0x1C00] and not any(img[0x1C00:0x1DC0]), "历史 cave 冲突"

    cave_va = APP_VA + CAVE_FILE
    h1_va = APP_VA + H1_FILE
    h2_va = APP_VA + H2_FILE
    h3_va = APP_VA + H3_FILE
    h1_next_va = APP_VA + H1_NEXT_FILE
    h3_next_va = APP_VA + H3_NEXT_FILE
    h2_target_va = APP_VA + H2_TARGET_FILE
    hole_va, event_va = HOLE["va"], EVENT_VA

    # ---- 汇编 + 编码 + 拼接（三段 16B 对齐） ----
    c1 = patch_cave(assemble(ASM_H1), cave_va, hole_va, event_va, h1_next_va, "h1")
    c2_va = cave_va + ((len(c1) + CAVE_SPLIT - 1) // CAVE_SPLIT) * CAVE_SPLIT
    c2 = patch_cave(assemble(ASM_H2), c2_va, hole_va, event_va, h2_target_va, "h2")
    c3_va = c2_va + ((len(c2) + CAVE_SPLIT - 1) // CAVE_SPLIT) * CAVE_SPLIT
    c3 = patch_cave(assemble(ASM_H3), c3_va, hole_va, event_va, h3_next_va, "h3")
    pad12 = c2_va - (cave_va + len(c1))
    pad23 = c3_va - (c2_va + len(c2))
    CAVE = c1 + b"\0" * pad12 + c2 + b"\0" * pad23 + c3
    assert len(CAVE) <= CAVE_LIMIT, (len(CAVE), CAVE_LIMIT)

    # ---- 审计 ----
    a1 = audit_cave(c1, cave_va, hole_va, event_va, h1_next_va, "h1")
    a2 = audit_cave(c2, c2_va, hole_va, event_va, h2_target_va, "h2")
    a3 = audit_cave(c3, c3_va, hole_va, event_va, h3_next_va, "h3")

    # ---- hook 新字 ----
    h1_new = enc_b(h1_va, cave_va)
    h2_new = enc_b(h2_va, c2_va)
    h3_new = enc_b(h3_va, c3_va)
    assert dec_b_target(h1_va, h1_new) == cave_va
    assert dec_b_target(h2_va, h2_new) == c2_va
    assert dec_b_target(h3_va, h3_new) == c3_va

    # ---- 落盘 ----
    (HERE / "cave_merged.bin").write_bytes(CAVE)
    NEW = (CAVE + h1_new.to_bytes(4, "little") + h2_new.to_bytes(4, "little")
           + h3_new.to_bytes(4, "little"))
    descs = [
        dict(i=0, name="cave_merged", kind="cave_merged", file=CAVE_FILE,
             va=cave_va, pa=APP_PA + CAVE_FILE, len=len(CAVE), src_off=0, stock_zero=True,
             prev_live_le=("00" * len(CAVE)),
             exp_gate="live ∈ {stock 全零, 本包 cave_merged.bin}",
             note="合并 cave：H1@%#x(%dB) / H2@%#x(%dB) / H3@%#x(%dB)"
                  % (cave_va, len(c1), c2_va, len(c2), c3_va, len(c3))),
        dict(i=1, name="hook_statpas", kind="hook_statpas", file=H1_FILE,
             va=h1_va, pa=APP_PA + H1_FILE, len=4, src_off=len(CAVE), stock_zero=False,
             prev_live_le=H1_STOCK.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock ff 03 18 d1, 本包 b}",
             note="file 0xCEEE80 sub sp,sp,#0x600 → b cave1"),
        dict(i=2, name="hook_fill_thunk", kind="hook_fill_thunk", file=H2_FILE,
             va=h2_va, pa=APP_PA + H2_FILE, len=4, src_off=len(CAVE) + 4, stock_zero=False,
             prev_live_le=H2_STOCK.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock 78 02 12 14, 本包 b}",
             note="file 0x8CB1B0 b #0xD4BB90 → b cave2"),
        dict(i=3, name="hook_g2_entry", kind="hook_g2_entry", file=H3_FILE,
             va=h3_va, pa=APP_PA + H3_FILE, len=4, src_off=len(CAVE) + 8, stock_zero=False,
             prev_live_le=H3_STOCK.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock 02 00 80 d2, 本包 b}",
             note="file 0x89B050 mov x2,#0 → b cave3"),
    ]
    assert [d["src_off"] for d in descs] == [0, len(CAVE), len(CAVE) + 4, len(CAVE) + 8]
    assert all(d["len"] == len(x) for d, x in zip(
        descs, [CAVE, h1_new.to_bytes(4, "little"), h2_new.to_bytes(4, "little"),
                h3_new.to_bytes(4, "little")]))
    assert len(NEW) <= 0x400 and len(descs) <= 8
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    (HERE / "payload_desc.bin").write_bytes(DESC)
    (HERE / "payload_new.bin").write_bytes(NEW)

    meta = dict(
        version="v7.0", name="stock 30p 正对照 + h1v3 60p 只读对照探针（双模式同探针）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/未碰 USB/未跑 gate；"
             "本包只读计数，不改任何数据/状态（3 hook 均 b→cave，cave 只写 DRAM 洞）",
        question="同一套探针下：stock 30p（PDAF 工作）与 h1v3 60p（不工作）在 "
                 "StatPas 入口 / fill thunk / G2 入口 / ctx+8 / ctx+0xAEAC / 事件 A6658 上"
                 "逐点差多少（每计数带 LR+ctx 身份标签，540 §六.3）",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - APP_VA；PA = VA + 0x3_00000000"),
        caves=dict(
            merged=dict(file=CAVE_FILE, va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE),
                        len=len(CAVE), limit=hex(CAVE_LIMIT),
                        sha256=hashlib.sha256(CAVE).hexdigest(),
                        stock_zero_span=[hex(CAVE_ZONE[0]), hex(CAVE_ZONE[1])],
                        split=dict(
                            cave1=dict(role="H1 StatPas 入口", va=hex(cave_va), off=0, len=len(c1)),
                            cave2=dict(role="H2 fill thunk", va=hex(c2_va),
                                       off=c2_va - cave_va, len=len(c2)),
                            cave3=dict(role="H3 G2 入口", va=hex(c3_va),
                                       off=c3_va - cave_va, len=len(c3)),
                            pad=dict(pad12=pad12, pad23=pad23))),
        ),
        hooks=dict(
            statpas=dict(name="statpas_entry", file=H1_FILE, site_va=hex(h1_va),
                         site_pa=hex(APP_PA + H1_FILE), orig_word=hex(H1_STOCK),
                         orig_le=H1_STOCK.to_bytes(4, "little").hex(),
                         orig_asm="sub sp, sp, #0x600",
                         orig_note="Isp_common_StatPas 函数入口第一条；x0=ctx，x30=调用者 LR",
                         new_word=hex(h1_new), new_le=h1_new.to_bytes(4, "little").hex(),
                         new_asm="b #%#x" % cave_va, target_va=hex(cave_va),
                         next_file=H1_NEXT_FILE, next_va=hex(h1_next_va),
                         next_word=hex(struct.unpack_from("<I", img, H1_NEXT_FILE)[0]),
                         context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX_H1],
                         replay_mode="cave1 末尾重放 sub sp,sp,#0x600 后 b 原 next",
                         sample="magic/count + x0(ctx) + LR(x30) + u32[x0+8] + "
                                "u32[x0+0xAEAC] + u32[x0+0x318] + u32[VA %#x]（事件 A6658）"
                                % EVENT_VA),
            fill_thunk=dict(name="fill_thunk", file=H2_FILE, site_va=hex(h2_va),
                            site_pa=hex(APP_PA + H2_FILE), orig_word=hex(H2_STOCK),
                            orig_le=H2_STOCK.to_bytes(4, "little").hex(),
                            orig_asm="b #0xD4BB90",
                            orig_note="fill thunk 唯一指令（b 到 fill 实现 0xD4BB90）；x30=调用者 LR",
                            new_word=hex(h2_new), new_le=h2_new.to_bytes(4, "little").hex(),
                            new_asm="b #%#x" % c2_va, target_va=hex(c2_va),
                            next_file=H2_TARGET_FILE, next_va=hex(h2_target_va),
                            next_word=hex(struct.unpack_from("<I", img, H2_TARGET_FILE)[0]),
                            context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX_H2],
                            replay_mode="cave2 末尾 b 原分支目标 0xD4BB90（无指令重放）",
                            sample="magic/count + LR ring[8] + LR 直方图 bin=(LR>>4)&0xF"),
            g2_entry=dict(name="g2_entry", file=H3_FILE, site_va=hex(h3_va),
                          site_pa=hex(APP_PA + H3_FILE), orig_word=hex(H3_STOCK),
                          orig_le=H3_STOCK.to_bytes(4, "little").hex(),
                          orig_asm="mov x2, #0",
                          orig_note="G2(0x89B050) 入口第一条；x0=desc(sp+0x358)、x1=ctx(monitor 的 x19)、"
                                    "x30=LR（◆ call-site 0x89C438 mov x1,x19 / add x0,sp,#0x358 / bl）",
                          new_word=hex(h3_new), new_le=h3_new.to_bytes(4, "little").hex(),
                          new_asm="b #%#x" % c3_va, target_va=hex(c3_va),
                          next_file=H3_NEXT_FILE, next_va=hex(h3_next_va),
                          next_word=hex(struct.unpack_from("<I", img, H3_NEXT_FILE)[0]),
                          context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX_H3],
                          replay_mode="cave3 末尾重放 mov x2,#0 后 b 原 next",
                          sample="magic/count + LR + x0 + x1 + u32[x1+0x3C]（ctx pas 标志 4B）"
                                 "；u8[x1+0x3C]=低字节；寄存器语义：x1=ctx（函数体 ldrb w4,[x3,#0x3c]，"
                                 "x3=x1+x2，x2=0），故 u8 标志在 ctx+0x3C，取 x1 而非 x0"),
        ),
        hole=dict(va=hex(hole_va), pa=hex(HOLE["pa"]),
                  read_range=[HOLE_READ_BEGIN, HOLE_READ_END],
                  write_span=[0x2000, 0x2310],
                  layout=[
                      dict(off="0x2000", size=4, writer="cave1", field="H1 magic=0xE1E1"),
                      dict(off="0x2004", size=4, writer="cave1", field="H1 count++（StatPas 调用次数）"),
                      dict(off="0x2008", size=4, writer="cave1", field="H1 idx=count&7"),
                      dict(off="0x2010+idx*0x20+0x00", size=8, writer="cave1", field="H1 槽 x0(ctx)"),
                      dict(off="0x2010+idx*0x20+0x08", size=8, writer="cave1", field="H1 槽 LR(x30)"),
                      dict(off="0x2010+idx*0x20+0x10", size=4, writer="cave1", field="u32[ctx+8]（PD 帧号）"),
                      dict(off="0x2010+idx*0x20+0x14", size=4, writer="cave1", field="u32[ctx+0xAEAC]（PD 主数据哨兵）"),
                      dict(off="0x2010+idx*0x20+0x18", size=4, writer="cave1", field="u32[ctx+0x318]"),
                      dict(off="0x2010+idx*0x20+0x1C", size=4, writer="cave1", field="u32[VA 0x1_160B6658]（事件 A6658）"),
                      dict(off="0x2120", size=4, writer="cave2", field="H2 magic=0xE2E2"),
                      dict(off="0x2124", size=4, writer="cave2", field="H2 count++（fill thunk 进入次数）"),
                      dict(off="0x2128", size=4, writer="cave2", field="H2 idx=count&7"),
                      dict(off="0x2130+idx*8", size=64, writer="cave2", field="H2 LR ring[8]（调用者返回地址）"),
                      dict(off="0x2170+bin*4", size=64, writer="cave2",
                           field="H2 LR 直方图 16 桶，bin=(LR>>4)&0xF"),
                      dict(off="0x2200", size=4, writer="cave3", field="H3 magic=0xE3E3"),
                      dict(off="0x2204", size=4, writer="cave3", field="H3 count++（G2 入口进入次数）"),
                      dict(off="0x2208", size=4, writer="cave3", field="H3 idx=count&7"),
                      dict(off="0x2210+idx*0x20+0x00", size=8, writer="cave3", field="H3 槽 LR"),
                      dict(off="0x2210+idx*0x20+0x08", size=8, writer="cave3", field="H3 槽 x0(desc=sp+0x358)"),
                      dict(off="0x2210+idx*0x20+0x10", size=8, writer="cave3", field="H3 槽 x1(ctx=x19)"),
                      dict(off="0x2210+idx*0x20+0x18", size=4, writer="cave3",
                           field="u32[[ctx+0x3C]..+0x3F]（ctx pas 标志 4B 打包；低字节=+0x3C）"),
                  ]),
        addresses=dict(
            statpas=dict(file=H1_FILE, va=hex(h1_va), x0_ctx_note="x0=ctx（入口 mov x25,x0 前）",
                         lr_expected_file=[hex(x + 4) for x in LR_H1_CALLERS],
                         lr_expected_call_site_file=[hex(x) for x in LR_H1_CALLERS]),
            fill_thunk=dict(file=H2_FILE, va=hex(h2_va), impl_file=hex(H2_TARGET_FILE),
                            impl_va=hex(h2_target_va),
                            lr_video_file=hex(LR_H2_VIDEO), lr_video_callsite_file="0x89e92c",
                            lr_still_file=hex(LR_H2_STILL), lr_still_callsite_file="0x8b4980",
                            lr_hist_bin=dict(video=(LR_H2_VIDEO >> 4) & 0xF,
                                             still=(LR_H2_STILL >> 4) & 0xF)),
            g2_entry=dict(file=H3_FILE, va=hex(h3_va),
                          regs="x0=desc(sp+0x358)、x1=ctx(=monitor x19)、x30=LR",
                          lr_video_callsite_file=hex(LR_H3_VIDEO_CALLSITE),
                          lr_video_file=hex(LR_H3_VIDEO_CALLSITE + 4),
                          lr_other_callsite_file=hex(LR_H3_OTHER_CALLSITE),
                          lr_other_file=hex(LR_H3_OTHER_CALLSITE + 4),
                          ctx_flag_offset="+0x3C（u8[x1+0x3C]，函数体 0x89B058 ldrb w4,[x3,#0x3c]）"),
            event=dict(va=hex(EVENT_VA), pa=hex(EVENT_PA), name="事件 A6658（J1）",
                       note="H1 cave 内直采绝对地址，写入每槽 +0x1C；不 hook"),
        ),
        audit=dict(cave1=a1, cave2=a2, cave3=a3),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x4000)],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v70.py：hook live ∈ {stock,本包 b}；cave live ∈ {零,本包}；"
                             "EXP=live；回读 NEW/EXP/DESC 一致后 ARM；--min 跳过 cave 现场读（假设全零）"),
        judge=dict(
            primary=[
                "CONTROL_CHAIN_ALIVE : 30p（正对照）H1/H2/H3 计数>0 且 H1 采到的 u32[ctx+8] 出现非 0",
                "TARGET_CE_ONLY     : 60p(h1v3) H1/H2/H3 计数>0（CE 链活着）但 H1 采到的 u32[ctx+8] 全 0（PD 数据面不产数）",
                "TARGET_DEAD        : 60p(h1v3) H1/H2/H3 计数全 0（视频路径根本没走到任一站点）",
            ],
            auxiliary=["PROBE_BLIND（magic 全缺/不一致 ⇒ hook 未装或洞未写，本份不得判读）",
                       "H1_VIDEO_LR（H1 LR file ∈ {0xDD0110,0xDDF8F4}）",
                       "H2_VIDEO_LR（H2 LR file=0x89E930 → 视频 vs 0x8B4984 → 静照）",
                       "H3_VIDEO_LR（H3 LR file=0x89C43C → 视频 vs 0x8ABECC → 另一函数）"],
            compare="必须用同一套 v7.0 探针、同一 boot 只触发一种模式；"
                    "分别跑 stock 30p 与 h1v3 60p 两次 read（--label stock30 / --label target60），"
                    "再用 read_v70.py --compare 对比两份 json；单份 60p 结果不得单独下结论。",
        ),
    )
    (HERE / "build_v70.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    print("=== v7.0 build OK ===")
    print("  cave_merged file %#06x len %dB <= %#x（H1 %dB @%#x / H2 %dB @%#x / H3 %dB @%#x；pad %d/%d）"
          % (CAVE_FILE, len(CAVE), CAVE_LIMIT, len(c1), cave_va, len(c2), c2_va,
             len(c3), c3_va, pad12, pad23))
    print("  H1 hook %#08x: %s -> %s  (b -> %#x)"
          % (H1_FILE, H1_STOCK.to_bytes(4, "little").hex(),
             h1_new.to_bytes(4, "little").hex(), cave_va))
    print("  H2 hook %#08x: %s -> %s  (b -> %#x)"
          % (H2_FILE, H2_STOCK.to_bytes(4, "little").hex(),
             h2_new.to_bytes(4, "little").hex(), c2_va))
    print("  H3 hook %#08x: %s -> %s  (b -> %#x)"
          % (H3_FILE, H3_STOCK.to_bytes(4, "little").hex(),
             h3_new.to_bytes(4, "little").hex(), c3_va))
    print("  NEW=%dB descs=%d NEW sha=%s" % (len(NEW), len(descs),
                                             hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A004000 / MB_FLAGS=1")
    print("  读窗 洞 PA %#x + %#x..%#x" % (HOLE["pa"], HOLE_READ_BEGIN, HOLE_READ_END))
    print("  H1 adrp 洞页+事件页；H2/H3 洞页；每 cave dc/dsb = %d/%d, %d/%d, %d/%d"
          % (a1["dc_civac"], a1["dsb"], a2["dc_civac"], a2["dsb"],
             a3["dc_civac"], a3["dsb"]))


if __name__ == "__main__":
    main()

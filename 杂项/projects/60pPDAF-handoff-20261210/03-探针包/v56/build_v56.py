#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v56.py -- v5.6「PAS 描述符填充链探针」构建（纯离线；不连相机/不碰 USB/不跑 gate）

目标（◆ 静态）：S5M2X V2.7 app 内 PAS 描述符（record+0x1C68）填充链：
  capture_seq_monitor (file 0x89C0E0)
    → builder 0x8CBDA0 @调用点 0x89E8E0（把 0x120B 请求消息填到全局 ctx+0x5E8）
    → 填充 thunk 0x8CB1B0 @调用点 0x89E92C（本包 hook A，入口采样）
    → 写者实现 0xD4BB90（msg+4==0 时 cbz 提前返回；否则 memcpy → record+0x1C68）
  进入填充块之前有两道门：
    门 A：file 0x89D408 `add x0,x0,#0x18,lsl#12`（本包 hook B；x0=[x20+0x198]，
          门值 = u16[x0+0x18000+0x854]，0x89D410/0x89D418 与 1/2 比较）
    门 B：file 0x89D458 `cbnz w1,#0x89E8BC`（本包 hook C；w1 = 旗标数组扫描结果，
          非零才进 0x89E8BC 填充块）

三个 hook + 三个 cave（6 desc，NEW<=0x400，MB_FLAGS=1）：
  A) 站点 file 0x8CB1B0：原指令 = `b 0xD4BB90`（◆ 镜像原字节 78021214）；4B 替换 b caveA。
     caveA 采样：magic 0xBABA、count++、idx=count&7；0x540+idx*8=x30(LR)；
     0x580+idx*8=x0；0x5C0+idx*8=x1；0x600+idx*4=u32[x0]；0x620+idx*4=u32[x0+4]（=msg+4 门字）；
     0x640+idx*4=u32[x1+4]；尾 b 0xD4BB90（=原指令语义；0x8CB1B4 是 udf 填充，不可达）。
  B) 站点 file 0x89D408：原指令 = `add x0,x0,#0x18,lsl#12`（◆ 00604091）；替换 b caveB。
     caveB 采样：magic 0xBBBB、count、idx；0x680+idx*8=x20；0x6C0+idx*8=[x20+0x198]；
     0x700+idx*4=u16[[x20+0x198]+0x18000+0x854]（门 A 值）；重放原 add 后 b 0x89D40C。
  C) 站点 file 0x89D458：原指令 = `cbnz w1,#0x89E8BC`（◆ 21a30035）；替换 b caveC。
     caveC 采样：magic 0xBCBC、count、idx；0x750+idx*4=w1；0x780+idx*8=x20；0x7C0+idx*8=x22；
     原指令是 PC 相对 CBZ 族，搬出站点后按语义重编码：cbnz w1→本地 .Ltaken，
     未取 b 0x89D45C（原 next），取 b 0x89E8BC（原目标）。

cave 选址（◆ capstone 审计）：
  任务给的 file 0x1A00..0x1DB4 经审计**不是空区**：0x19BC..0x1B77 是 28 条 16B 槽的
  adrp/add/br x16 尾调用 veneer 表（stock 非零，禁止覆盖）。真正的 stock 零填充从
  file 0x1B78 起、一直延伸到 0x3000 之后（0x1B78..0x3000 共 5256B 全零）。
  故本包三 cave 放 file 0x1B80/0x1C40/0x1CE0（全部在 0x1B80..0x1DC0 内，避开 v5.4
  cave 0x1DC0..0x1E84 与 v5.5 cave 0x1E90..0x1F6C），每洞长度 <=0xC0。
  洞：VA 0x1_1A000000 / PA 0x4_1A000000；三 hook 共写 0x500..0x83F。

运行：.venv-mac/bin/python work/s9port/probe/v56/build_v56.py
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

# cave 区：stock 零填充 0x1B78..0x3000（审计见 docstring；三洞都落 0x1B80..0x1DC0）
CAVE_AREA_BEGIN = 0x1B80
CAVE_AREA_HARD_END = 0x1DC0          # 不碰 v5.4 cave(0x1DC0..0x1E84)/v5.5 cave(0x1E90..)
V54_CAVE = (0x1DC0, 0x1E84)
V55_CAVE = (0x1E90, 0x1F6C)
VENEER_TABLE = (0x19BC, 0x1B78)      # stock 非零！禁止覆盖

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)

# ---------------- 三个 hook 站点（原字节必须从镜像断言） ----------------
HOOKS = {
    "fill": dict(
        name="fill_thunk_entry", file=0x8CB1B0,
        orig_expect=0x14120278,        # b #0xD4BB90
        orig_asm="b #0xD4BB90",
        replay="tail_b_orig_target",   # 原指令为无条件尾 b，语义 = 跳 0xD4BB90
        target_file=0xD4BB90,          # 原指令目标（写者实现入口）
        next_file=0x8CB1B4,            # udf #0（不可达，仅记录）
        next_word_expect=0x00000000,
        cave_key="fill",
    ),
    "gateA": dict(
        name="doorA_gate_a", file=0x89D408,
        orig_expect=0x91406000,        # add x0, x0, #0x18, lsl #12
        orig_asm="add x0, x0, #0x18, lsl #12",
        replay="replay_orig_then_next",
        next_file=0x89D40C,            # ldrh w0,[x0,#0x854]
        next_word_expect=0x7950A800,
        cave_key="gateA",
    ),
    "gateB": dict(
        name="doorB_cbnz", file=0x89D458,
        orig_expect=0x3500A321,        # cbnz w1, #0x89E8BC
        orig_asm="cbnz w1, #0x89E8BC",
        replay="reencode_cond",        # PC 相对，搬移后按语义重编码
        next_file=0x89D45C,            # cbnz 未取（原 next）
        next_word_expect=0x39410260,
        taken_file=0x89E8BC,           # cbnz 取（原目标）
        cave_key="gateB",
    ),
}

# 站点上下文原字节（构建断言，防镜像漂移；仅记录/审计用）
HOOK_CTX = {
    "fill": [
        (0x8CB1A0, 0x1411FE90, "b #0xD4ABE0"),
        (0x8CB1A4, 0x00000000, "udf"),
        (0x8CB1A8, 0x00000000, "udf"),
        (0x8CB1AC, 0x00000000, "udf"),
        (0x8CB1B0, 0x14120278, "b #0xD4BB90  <- hook A 站点"),
        (0x8CB1B4, 0x00000000, "udf（原 next，不可达）"),
        (0x8CB1B8, 0x00000000, "udf"),
        (0x8CB1C0, 0x141203DC, "b #0xD4C130"),
    ],
    "gateA": [
        (0x89D3FC, 0x3940EE60, "ldrb w0,[x19,#0x3b]"),
        (0x89D400, 0x340001E0, "cbz w0,#0x89D43C"),
        (0x89D404, 0xF940CE80, "ldr x0,[x20,#0x198]"),
        (0x89D408, 0x91406000, "add x0,x0,#0x18,lsl#12  <- hook B 站点"),
        (0x89D40C, 0x7950A800, "ldrh w0,[x0,#0x854]"),
        (0x89D410, 0x7100041F, "cmp w0,#1"),
        (0x89D414, 0x540000E0, "b.eq #0x89D430"),
        (0x89D418, 0x7100081F, "cmp w0,#2"),
        (0x89D41C, 0x54000100, "b.eq #0x89D43C"),
    ],
    "gateB": [
        (0x89D43C, 0x52800001, "mov w1,#0"),
        (0x89D440, 0xF9405FE2, "ldr x2,[sp,#0xb8]"),
        (0x89D444, 0x384016C0, "ldrb w0,[x22],#1"),
        (0x89D448, 0x7100001F, "cmp w0,#0"),
        (0x89D44C, 0x1A800021, "csel w1,w1,w0,eq"),
        (0x89D450, 0xEB0202DF, "cmp x22,x2"),
        (0x89D454, 0x54FFFF81, "b.ne #0x89D444"),
        (0x89D458, 0x3500A321, "cbnz w1,#0x89E8BC  <- hook C 站点"),
        (0x89D45C, 0x39410260, "ldrb w0,[x19,#0x40]"),
    ],
}

# ---------------- 洞字段布局（本包写入面 0x500..0x83F） ----------------
IDX = dict(
    # Hook A（填充 thunk 入口）
    a_magic=0x500, a_count=0x504,
    a_lr=0x540, a_x0=0x580, a_x1=0x5C0,
    a_m0=0x600, a_m4=0x620, a_f4=0x640,
    a_flush=(0x500, 0x680),
    # Hook B（门 A 现场）
    b_magic=0x660, b_count=0x664, b_idx=0x668,
    b_x20=0x680, b_mid=0x6C0, b_gate=0x700,
    b_flush=(0x640, 0x740),
    # Hook C（门 B 现场）
    c_magic=0x740, c_count=0x744, c_idx=0x748,
    c_w1=0x750, c_x20=0x780, c_x22=0x7C0,
    c_flush=(0x740, 0x840),
    write_min=0x500, write_max=0x840,
)

MAGIC_FILL = 0xBABA
MAGIC_GATE_A = 0xBBBB
MAGIC_GATE_B = 0xBCBC
IDX_MASK = 7

# ================================================================ cave 汇编
# 约定：只用 x10-x17 scratch（A64 调用者保存），不动 x0-x9/x18/x19-x30/SP；
#       不读写栈（本包三 cave 都无栈帧）；adrp 占位 0xDEAD00xx；长 b 占位 0xBEEF00xx。

ASM_FILL = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页（build 时编码） */
    movz    w11, #0xBABA
    str     w11, [x10, #0x500]          /* magic */
    ldr     w11, [x10, #0x504]
    add     w11, w11, #1
    str     w11, [x10, #0x504]          /* count++ */
    and     w12, w11, #7                /* idx = count & 7 */
    add     x13, x10, #0x500
    dc      civac, x13                  /* magic/count 先落盘 */
    dsb     ish
    /* 0x540+idx*8 = x30 (LR = 调用点返回地址) */
    add     x13, x10, #0x540
    add     x13, x13, x12, lsl #3
    str     x30, [x13]
    /* 0x580+idx*8 = x0 (msg = ctx+0x5E8) */
    add     x13, x10, #0x580
    add     x13, x13, x12, lsl #3
    str     x0, [x13]
    /* 0x5C0+idx*8 = x1 */
    add     x13, x10, #0x5C0
    add     x13, x13, x12, lsl #3
    str     x1, [x13]
    /* x0 在 app VA 范围（PA/VA 高 32 位 == 1）才 deref：u32[x0]/u32[x0+4] */
    lsr     x13, x0, #32
    cmp     x13, #1
    b.ne    .Lskip0
    ldr     w13, [x0]
    add     x14, x10, #0x600
    add     x14, x14, x12, lsl #2
    str     w13, [x14]                  /* 0x600+idx*4 = u32[x0] */
    ldr     w13, [x0, #4]
    add     x14, x10, #0x620
    add     x14, x14, x12, lsl #2
    str     w13, [x14]                  /* 0x620+idx*4 = u32[x0+4] = msg+4 */
.Lskip0:
    /* x1 同样范围检查后采 u32[x1+4] */
    lsr     x13, x1, #32
    cmp     x13, #1
    b.ne    .Lskip1
    ldr     w13, [x1, #4]
    add     x14, x10, #0x640
    add     x14, x14, x12, lsl #2
    str     w13, [x14]                  /* 0x640+idx*4 = u32[x1+4] */
.Lskip1:
    add     x13, x10, #0x500
    add     x14, x10, #0x680
.Lflush:
    dc      civac, x13
    add     x13, x13, #0x40
    cmp     x13, x14
    b.lo    .Lflush
    dsb     ish
    .word   0xBEEF0000                  /* b 原指令目标 file 0xD4BB90（尾 b，x30 原样） */
"""

ASM_GATE_A = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页（build 时编码） */
    movz    w11, #0xBBBB
    str     w11, [x10, #0x660]          /* magic */
    ldr     w11, [x10, #0x664]
    add     w11, w11, #1
    str     w11, [x10, #0x664]          /* count++ */
    and     w12, w11, #7                /* idx */
    add     x13, x10, #0x660
    dc      civac, x13
    dsb     ish
    /* 0x668 = idx（样本槽号） */
    add     x13, x10, #0x668
    str     w12, [x13]
    /* 0x680+idx*8 = x20 */
    add     x13, x10, #0x680
    add     x13, x13, x12, lsl #3
    str     x20, [x13]
    lsr     x13, x20, #32
    cmp     x13, #1
    b.ne    .LskipB
    ldr     x14, [x20, #0x198]          /* 中间指针 */
    add     x13, x10, #0x6C0
    add     x13, x13, x12, lsl #3
    str     x14, [x13]
    lsr     x13, x14, #32
    cmp     x13, #1
    b.ne    .LskipB
    add     x13, x14, #0x18, lsl #12    /* = mid + 0x18000 */
    ldrh    w15, [x13, #0x854]          /* 门 A 值 */
    add     x13, x10, #0x700
    add     x13, x13, x12, lsl #2
    str     w15, [x13]
.LskipB:
    add     x13, x10, #0x640
    add     x14, x10, #0x740
.LflushB:
    dc      civac, x13
    add     x13, x13, #0x40
    cmp     x13, x14
    b.lo    .LflushB
    dsb     ish
    add     x0, x0, #0x18, lsl #12      /* 重放原指令 */
    .word   0xBEEF0000                  /* b 原 next file 0x89D40C */
"""

ASM_GATE_B = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页（build 时编码） */
    movz    w11, #0xBCBC
    str     w11, [x10, #0x740]          /* magic */
    ldr     w11, [x10, #0x744]
    add     w11, w11, #1
    str     w11, [x10, #0x744]          /* count++ */
    and     w12, w11, #7                /* idx */
    add     x13, x10, #0x740
    dc      civac, x13
    dsb     ish
    /* 0x748 = idx（样本槽号） */
    add     x13, x10, #0x748
    str     w12, [x13]
    /* 0x750+idx*4 = w1（扫描结果：非零才进填充块） */
    add     x13, x10, #0x750
    add     x13, x13, x12, lsl #2
    str     w1, [x13]
    /* 0x780+idx*8 = x20 */
    add     x13, x10, #0x780
    add     x13, x13, x12, lsl #3
    str     x20, [x13]
    /* 0x7C0+idx*8 = x22（扫描游标，退出时 == [sp+0xB8]） */
    add     x13, x10, #0x7C0
    add     x13, x13, x12, lsl #3
    str     x22, [x13]
    add     x13, x10, #0x740
    add     x14, x10, #0x840
.LflushC:
    dc      civac, x13
    add     x13, x13, #0x40
    cmp     x13, x14
    b.lo    .LflushC
    dsb     ish
    /* 原指令 cbnz w1,#0x89E8BC 是 PC 相对 CBZ 族，搬移后按语义重编码 */
    cbnz    w1, .LtakenC
    .word   0xBEEF0000                  /* 未取：b 原 next file 0x89D45C */
.LtakenC:
    .word   0xBEEF0001                  /* 取：b 原目标 file 0x89E8BC */
"""

ADRP_TARGETS = {0: HOLE["va"]}
ADRP_MAGIC = 0xDEAD0000
BR_MAGIC = 0xBEEF0000
NOP_WORD = 0xD503201F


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
    assert na == 1, na
    assert nb == len(br_targets), (nb, br_targets)
    return bytes(out)


# ---------------------------------------------------------------- 指令级静态审计
def audit_cave(kind, code, cave_va):
    """capstone 逐指令审计：adrp 页 / 洞写白名单 / guard 后 deref / 重放 / 尾 b / 无栈写。"""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64_const import ARM64_OP_MEM

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    ins = list(md.disasm(code, cave_va))
    assert len(ins) * 4 == len(code), (len(ins), len(code))

    pages, memops, branches, dc_idx, dsb, writes_regs = [], [], [], [], 0, set()
    for i, x in enumerate(ins):
        mn = x.mnemonic
        if mn == "adrp":
            pages.append(x.operands[1].imm)
        elif mn == "dc":
            dc_idx.append(i)
        elif mn == "dsb":
            dsb += 1
        if mn.startswith("b.") or mn in ("cbz", "cbnz"):
            tgt = x.operands[-1].imm
            assert cave_va <= tgt < cave_va + len(code), ("branch out", hex(tgt))
            branches.append((i, (tgt - cave_va) // 4, mn))
        # 写入寄存器集合（第一操作数为 Wt/Xt 且非 store/compare）
        if mn in ("movz", "and", "add", "lsr", "ldr", "ldrh", "mrs", "adrp") and x.operands:
            op = x.operands[0]
            if op.type == 1:  # ARM64_OP_REG
                writes_regs.add(x.reg_name(op.reg))
        for op in x.operands:
            if op.type == ARM64_OP_MEM:
                memops.append((i, mn, x.reg_name(op.mem.base), op.mem.disp,
                               bool(mn.startswith("st"))))

    assert pages == [HOLE["va"]], pages
    assert dsb >= 1 and dc_idx, (dc_idx, dsb)
    sp_ops = [m for m in memops if m[2] == "sp"]
    assert not sp_ops, ("cave 不得动栈", sp_ops)

    pfx = {"fill": "a", "gateA": "b", "gateB": "c"}[kind]
    hole_writes = []            # 直接 [x10,#imm] 写
    slot_writes = []            # [x13],[x14] 槽写
    guard_reads = []            # 对 x0/x1/x20 的 deref
    other_loads = []
    for i, mn, base, disp, isw in memops:
        if base == "x10":
            if isw:
                hole_writes.append((i, disp & 0xFFFFFFFF))
            else:
                assert disp == IDX[pfx + "_count"], (mn, hex(disp))
                other_loads.append((i, disp))
        elif isw and base in ("x13", "x14"):
            assert disp == 0, (i, mn, hex(disp))
            slot_writes.append((i, base))
        elif isw:
            raise AssertionError("unexpected write base %s at %s" % (base, mn))
        else:
            guard_reads.append((i, base, disp & 0xFFFFFFFF, mn))
            other_loads.append((i, disp))

    # 洞写白名单：写偏移（直接 + 槽基址窗口）
    direct_offsets = sorted(set(o for _, o in hole_writes))
    assert direct_offsets == [IDX[pfx + "_magic"], IDX[pfx + "_count"]], direct_offsets
    magic_i = min(i for i, o in hole_writes if o == IDX[pfx + "_magic"])
    count_i = min(i for i, o in hole_writes if o == IDX[pfx + "_count"])
    assert magic_i < count_i
    assert magic_i < dc_idx[0], "magic 早 flush 必须在 count 写之后立刻发生（见汇编次序）"
    if guard_reads:
        assert dc_idx[0] < min(i for i, base, _, _ in guard_reads), "早 flush 必须在 deref 之前"

    # 尾 b / 重放断言
    last = struct.unpack_from("<I", code, len(code) - 4)[0]
    tail_pc = cave_va + len(code) - 4
    if kind == "fill":
        # 尾 b = 原指令语义（原指令本身就是 b），最后一条就是尾 b
        assert dec_b_target(tail_pc, last) == HOOKS["fill"]["target_file"] + APP_VA
        replay_off = None
    elif kind == "gateA":
        assert struct.unpack_from("<I", code, len(code) - 8)[0] == HOOKS["gateA"]["orig_expect"]
        assert dec_b_target(tail_pc, last) == HOOKS["gateA"]["next_file"] + APP_VA
        replay_off = len(code) - 8
    else:
        # gateB：cbnz(local) + 未取 b + 取 b；最后两条 = 两个长 b
        assert dec_b_target(cave_va + len(code) - 8, struct.unpack_from("<I", code, len(code) - 8)[0]) \
            == HOOKS["gateB"]["next_file"] + APP_VA
        assert dec_b_target(tail_pc, last) == HOOKS["gateB"]["taken_file"] + APP_VA
        # 重放条件：有且只有一条 cbnz w1 本地分支，指向取分支长 b
        cbnz = [(i, t) for i, t, mn in branches if mn == "cbnz"]
        assert len(cbnz) == 1 and cbnz[0][1] == len(ins) - 1, cbnz
        replay_off = cbnz[0][0] * 4

    # 无 MSR/MRS NZCV（不依赖 EL0 可写性；已静态确认两分支到首个置旗标指令间无旗标消费者）
    assert not any(x.mnemonic == "msr" for x in ins)
    # 不写 callee-saved / 参数寄存器
    forbidden = {"x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9",
                 "x18", "x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26",
                 "x27", "x28", "x29", "x30", "sp", "w1"}
    if kind == "gateA":
        forbidden = forbidden - {"x0"}      # 重放原指令 add x0,... 允许改 x0（原语义）
    bad = writes_regs & forbidden
    assert not bad, ("改动了禁改寄存器", sorted(writes_regs))
    # 每个 cave 只允许 x10-x17 作 scratch（ldr 到 w11 等）
    for rn in writes_regs:
        allowed = ("x10", "w11", "w12", "x12", "x13", "x14", "w13", "w15")
        if kind == "gateA":
            allowed = allowed + ("x0",)
        assert rn in allowed, rn

    # 洞写偏移（含槽窗口）白名单
    win = {
        "fill": (0x500, 0x660, "0x540", "0x580", "0x5C0", "0x600", "0x620", "0x640"),
        "gateA": (0x640, 0x740, "0x680", "0x6C0", "0x700"),
        "gateB": (0x740, 0x840, "0x750", "0x780", "0x7C0"),
    }[kind]
    assert win[0] <= IDX[pfx + "_flush"][0] < win[1]
    # deref 偏移白名单
    if kind == "fill":
        assert sorted(set(o for _, _, o, _ in guard_reads)) == [0, 0x4], guard_reads
        assert len(guard_reads) == 3, guard_reads
        # 最后一个 guard 分支之后才能 deref x0/x1：三个 deref 都在对应 b.ne 之后
        guard_branches = [i for i, t, mn in branches if mn == "b.ne"]
        assert len(guard_branches) == 2, branches
        assert min(i for i, _, _, _ in guard_reads) > guard_branches[0]
    elif kind == "gateA":
        assert sorted(set(o for _, _, o, _ in guard_reads)) == [0x198, 0x854], guard_reads
        guard_branches = [i for i, t, mn in branches if mn == "b.ne"]
        assert len(guard_branches) == 2
        read_198 = [i for i, b, o, _ in guard_reads if o == 0x198]
        read_854 = [i for i, b, o, _ in guard_reads if o == 0x854]
        assert max(read_198) > guard_branches[0]
        assert min(read_854) > guard_branches[1]
    else:
        assert not any(o for _, _, o, _ in guard_reads if o not in (0,)), guard_reads
        assert len(guard_reads) == 0, guard_reads   # gateB 无 deref

    return dict(insn=len(ins), code_len=len(code),
                adrp_pages=[hex(p) for p in pages],
                dc_civac=len(dc_idx), dsb=dsb,
                direct_hole_writes=[(i, hex(o)) for i, o in sorted(hole_writes)],
                slot_writes=[hex(i) for i, _ in slot_writes],
                deref_reads=[(i, b, hex(o), mn) for i, b, o, mn in guard_reads],
                cond_branches=[(i, t, mn) for i, t, mn in branches],
                replay_off=replay_off,
                tail_b=hex(dec_b_target(tail_pc, last)),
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
        if "next_file" in h:
            nw = struct.unpack_from("<I", img, h["next_file"])[0]
            h["next_word"] = nw
            assert nw == h["next_word_expect"], (k, hex(nw))
            h["next_va"] = APP_VA + h["next_file"]
        if "target_file" in h:
            h["target_va"] = APP_VA + h["target_file"]
        if "taken_file" in h:
            h["taken_va"] = APP_VA + h["taken_file"]
        print("  %-5s file %#08X VA %#011X PA %#011X orig %s (%s)  next file %#08X (%s)"
              % (k, h["file"], h["site_va"], h["site_pa"], h["orig_le"], h["orig_asm"],
                 h.get("next_file", 0), hex(h.get("next_word", 0))))
        for f, ew, note in HOOK_CTX[k]:
            aw = struct.unpack_from("<I", img, f)[0]
            assert aw == ew, (k, hex(f), hex(aw), hex(ew))
    # fill 站点原指令是尾 b，其目标应等于 target_file 的 VA
    assert dec_b_target(HOOKS["fill"]["site_va"], site_words["fill"]) == \
        APP_VA + HOOKS["fill"]["target_file"]
    # gateB 原指令 cbnz 目标 = 0x89E8BC（CBZ 编码断言）
    gw = site_words["gateB"]
    assert (gw & 0x7F000000) == 0x35000000, hex(gw)
    off = ((gw >> 5) & 0x7FFFF) << 2
    if off & (1 << 20):
        off -= 1 << 21
    assert HOOKS["gateB"]["site_va"] + off == APP_VA + HOOKS["gateB"]["taken_file"], hex(off)
    print("  fill 站点原 b 目标 = %#x（=file 0xD4BB90）OK"
          % (APP_VA + HOOKS["fill"]["target_file"]))
    print("  gateB 原 cbnz 目标 = %#x（=file 0x89E8BC）OK"
          % (APP_VA + HOOKS["gateB"]["taken_file"]))

    # ---- 1) cave 选址：stock 零区断言 ----
    print("\n=== 1) cave 选址（stock 零填充 + capstone 审计）===")
    assert any(img[i] for i in range(*VENEER_TABLE)), "veneer 表应为非零（选址判断依据）"
    assert not any(img[0x1B78:0x3000]), "0x1B78..0x3000 应为 stock 零填充"
    print("  0x19BC..0x1B78 = veneer 表（stock 非零，避开）；0x1B78..0x3000 stock 全零 OK")

    order = [("fill", 0x1B80), ("gateA", 0x1C40), ("gateB", 0x1CE0)]
    asms = {"fill": ASM_FILL, "gateA": ASM_GATE_A, "gateB": ASM_GATE_B}
    br_map = {"fill": {0: APP_VA + HOOKS["fill"]["target_file"]},
              "gateA": {0: APP_VA + HOOKS["gateA"]["next_file"]},
              "gateB": {0: APP_VA + HOOKS["gateB"]["next_file"],
                        1: APP_VA + HOOKS["gateB"]["taken_file"]}}
    caves, audits, cave_bins = {}, {}, {}
    for kind, file0 in order:
        va0 = APP_VA + file0
        raw = assemble(asms[kind])
        code = patch_words(raw, va0, br_map[kind])
        assert len(code) % 4 == 0
        assert file0 + len(code) <= CAVE_AREA_HARD_END, (kind, hex(file0 + len(code)))
        # stock 零区断言：本包 cave 覆盖的 stock 字节必须全零（不破坏 veneer/代码）
        span = img[file0:file0 + len(code)]
        assert not any(span), (kind, "cave span 非 stock 零", hex(file0))
        aud = audit_cave(kind, code, va0)
        caves[kind] = dict(file=file0, va=va0, pa=APP_PA + file0,
                           va_hex="0x1_%X" % va0, pa_hex="0x4_%X" % (APP_PA + file0),
                           len=len(code), insn=aud["insn"],
                           sha256=hashlib.sha256(code).hexdigest(),
                           stock_zero_span=[hex(file0), hex(file0 + len(code))])
        audits[kind] = aud
        cave_bins[kind] = code
        print("  cave_%-5s file %#06X..%#06X VA %#011X len %3dB/%2d insn  tail -> %s"
              % (kind, file0, file0 + len(code), va0, len(code), aud["insn"], aud["tail_b"]))

    assert caves["fill"]["file"] + caves["fill"]["len"] <= caves["gateA"]["file"]
    assert caves["gateA"]["file"] + caves["gateA"]["len"] <= caves["gateB"]["file"]
    assert caves["gateB"]["file"] + caves["gateB"]["len"] <= CAVE_AREA_HARD_END
    total_cave = sum(c["len"] for c in caves.values())
    print("  三 cave 合计 %dB（区域 0x1B80..0x1DC0=576B）OK" % total_cave)

    # ---- 2) hook 新字节（b cave） ----
    print("\n=== 2) hook 新字（b cave）===")
    for kind, h in HOOKS.items():
        assert h["cave_key"] == kind
        cva = caves[kind]["va"]
        nw = enc_b(h["site_va"], cva)
        target = dec_b_target(h["site_va"], nw)
        assert target == cva
        h["new_word"] = nw
        h["new_le"] = nw.to_bytes(4, "little").hex()
        h["new_asm"] = "b #%#x" % cva
        print("  %-5s %#08X -> %#08X  %s -> %s" % (kind, h["site_va"], cva,
                                                    h["orig_le"], h["new_le"]))

    # ---- 3) staging 计划（6 desc：3 cave + 3 hook） ----
    print("\n=== 3) staging 计划 ===")
    descs, newbuf = [], bytearray()
    for kind, _ in order:
        c = caves[kind]
        descs.append(dict(i=len(descs), src="cave_%s.bin" % kind, kind=kind,
                          dst_pa=c["pa"], dst_va=c["va"], file=c["file"], len=c["len"],
                          src_off=len(newbuf),
                          new="cave_%s.bin（本文件汇编，sha %s）" % (kind, c["sha256"][:12]),
                          exp=None, exp_rule="EXP=现场 live（cave 区可为任意）"))
        newbuf += cave_bins[kind]
    for kind, _ in order:
        h = HOOKS[kind]
        descs.append(dict(i=len(descs), src="hook_%s" % kind, kind=kind,
                          dst_pa=h["site_pa"], dst_va=h["site_va"], file=h["file"], len=4,
                          src_off=len(newbuf),
                          new="b #%#x（本包）" % caves[kind]["va"],
                          exp=None, exp_rule="EXP=现场 live，门禁 ∈ {stock,本包 b}"))
        newbuf += struct.pack("<I", h["new_word"])
    NEW = bytes(newbuf)
    assert len(NEW) == total_cave + 12
    assert len(NEW) <= 0x400, "NEW %dB > 0x400" % len(NEW)
    desc_bytes = b"".join(struct.pack("<QII", d["dst_pa"], d["len"], d["src_off"])
                          for d in descs)
    for d in descs:
        print("  [%d] %-14s dst PA %#011X len %3d src_off %3d  %s"
              % (d["i"], d["src"], d["dst_pa"], d["len"], d["src_off"], d["new"]))
    print("  NEW=%dB NDESC=%d DESC=%s" % (len(NEW), len(descs), desc_bytes.hex()))

    # ---- 4) 洞字段表 ----
    fields = []
    def add(off, size, name, meaning):
        fields.append(dict(off=off, size=size, name=name, meaning=meaning))
    add(IDX["a_magic"], 4, "fill_magic", "0xBABA = 填充 thunk(0x8CB1B0) 执行过")
    add(IDX["a_count"], 4, "fill_count", "hook A 命中次数（idx=count&7）")
    for i in range(8):
        add(IDX["a_lr"] + i * 8, 8, "fill_LR[%d]" % i,
            "x30 入口值 = 调用点返回地址（0x89E930=视频 capture monitor）")
    for i in range(8):
        add(IDX["a_x0"] + i * 8, 8, "fill_x0[%d]" % i,
            "x0 = msg 指针（应 = [ctx+0x1F0]+0x5E8 = 全局 ctx+0x5E8）")
    for i in range(8):
        add(IDX["a_x1"] + i * 8, 8, "fill_x1[%d]" % i,
            "x1 = 调用点 [sp+0xB0]+0x190")
    for i in range(8):
        add(IDX["a_m0"] + i * 4, 4, "fill_msg0[%d]" % i, "u32[msg+0] = req[0]（builder 首字段）")
    for i in range(8):
        add(IDX["a_m4"] + i * 4, 4, "fill_msg4[%d]" % i,
            "u32[msg+4] = req[4]（type/idx/status 打包字；写者 0xD4BBE4 门：==0 提前返回）")
    for i in range(8):
        add(IDX["a_f4"] + i * 4, 4, "fill_x1p4[%d]" % i, "u32[x1+4]")
    add(IDX["b_magic"], 4, "gateA_magic", "0xBBBB = 门 A 站点(0x89D408) 执行过")
    add(IDX["b_count"], 4, "gateA_count", "hook B 命中次数")
    add(IDX["b_idx"], 4, "gateA_idx", "对应样本槽号（= count&7）")
    for i in range(8):
        add(IDX["b_x20"] + i * 8, 8, "gateA_x20[%d]" % i, "x20（门 A 上下文结构指针）")
    for i in range(8):
        add(IDX["b_mid"] + i * 8, 8, "gateA_mid[%d]" % i, "[x20+0x198]（add 前 x0 值）")
    for i in range(8):
        add(IDX["b_gate"] + i * 4, 4, "gateA_gate[%d]" % i,
            "门 A 值 = u16[[x20+0x198]+0x18000+0x854]；期望 1 或 2（0x89D410/0x89D418）")
    add(IDX["c_magic"], 4, "gateB_magic", "0xBCBC = 门 B 站点(0x89D458) 执行过")
    add(IDX["c_count"], 4, "gateB_count", "hook C 命中次数")
    add(IDX["c_idx"], 4, "gateB_idx", "对应样本槽号（= count&7）")
    for i in range(8):
        add(IDX["c_w1"] + i * 4, 4, "gateB_w1[%d]" % i,
            "w1 = 旗标数组扫描结果；!=0 ⇒ cbnz 取 ⇒ 进填充块 0x89E8BC")
    for i in range(8):
        add(IDX["c_x20"] + i * 8, 8, "gateB_x20[%d]" % i, "x20（与门 A 同一结构）")
    for i in range(8):
        add(IDX["c_x22"] + i * 8, 8, "gateB_x22[%d]" % i,
            "x22 = 扫描游标（退出时 = [sp+0xB8]）")

    # ---- 5) 静态判据（写入 JSON 供 read 判读） ----
    judge_meta = dict(
        fill=dict(hook="fill", station="0x8CB1B0",
                  expectation="60p 录制中执行 ⇒ count>0；LR 应为 0x89E930（video monitor）",
                  labels=["FILL_NOT_RUN", "FILL_RUN_MSG4_0", "FILL_RUN"]),
        doorA=dict(hook="gateA", station="0x89D408",
                   value_expr="u16[[x20+0x198]+0x18000+0x854]",
                   branches={"1": "0x89D430 预处理 → 0x89D43C 扫描",
                             "2": "0x89D43C 扫描（直通）",
                             "other": "0x89D420 旁路（bl 0x89AD70）→ 汇聚 0x89D43C 扫描"},
                   labels=["DOOR_A_PASS", "DOOR_A_BLOCK"]),
        doorB=dict(hook="gateB", station="0x89D458",
                   value_expr="w1 = 旗标数组扫描结果（csel 累加）",
                   taken="w1!=0 ⇒ 0x89E8BC 填充块入口",
                   labels=["DOOR_B_PASS", "DOOR_B_BLOCK"]),
        decision_order=["HOOK_NOT_RUN", "FILL_RUN_MSG4_0 / FILL_RUN",
                        "DOOR_B_BLOCK", "DOOR_A_BLOCK", "OTHER"],
        static_notes=[
            "门 A 三个分支最终都汇聚到 0x89D43C 旗标扫描（0x89D430 只插一次 bl 0x34A770 预处理），"
            "因此门 A 值不直接阻断扫描；真正决定是否进填充块的是门 B 的 w1。",
            "0x89D400 cbz w0 ⇒ 0x89D43C 会绕过 hook B（门 A 站点），故 caveB count 可小于 caveC。",
            "0x89D3FC cbz w0 ⇒ 0x89D43C 同理是另一条绕过门 A 的路径。",
            "caveC 的 w1 是扫描结果；caveC 命中而 w1 全 0 ⇒ 填充块因门 B 未进（DOOR_B_BLOCK）。",
            "hook A 站点是尾 b thunk 入口，x30 = 调用点返回地址，用于区分视频/静照调用点。",
        ],
    )

    # ---- 6) 写产物 ----
    print("\n=== 6) 写产物 ===")
    for kind, code in cave_bins.items():
        (HERE / ("cave_%s.bin" % kind)).write_bytes(code)
        print("  cave_%s.bin %dB sha %s" % (kind, len(code),
                                            hashlib.sha256(code).hexdigest()[:16]))

    meta = dict(
        version="v5.6",
        name="PAS 描述符填充链探针（thunk 执行 + 门 A + 门 B）",
        generated_by="work/s9port/probe/v56/build_v56.py",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va_base="0x1_1CA36000", pa_base="0x4_1CA36000",
                 file_rule="file = VA - 0x1_1CA36000"),
        hole=dict(va="0x1_1A000000", pa="0x4_1A000000", write_range=[0x500, 0x840],
                  fields=fields),
        caves=caves,
        hooks={k: {kk: vv for kk, vv in v.items() if kk != "orig_expect"}
               for k, v in HOOKS.items()},
        hook_context={k: [dict(file=f, word="0x%08X" % w, note=n) for f, w, n in v]
                      for k, v in HOOK_CTX.items()},
        audit=audits,
        cave_layout=dict(
            area="file 0x1B80..0x1DC0（stock 零填充；0x19BC..0x1B78 为 veneer 表，禁止覆盖）",
            veneer_table=["0x19BC", "0x1B78"],
            stock_zero_run=["0x1B78", "0x3000"],
            avoids=dict(v54=["0x1DC0", "0x1E84"], v55=["0x1E90", "0x1F6C"]),
            total_len=total_cave,
        ),
        stage=dict(descs=descs, ndesc=len(descs), desc_bytes_hex=desc_bytes.hex(),
                   new_total=len(NEW), exp_total=len(NEW), limit="0x400", flags=1,
                   flags_note="代码补丁必须 MB_FLAGS=1（ic ialluis）",
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x1000)],
                   gate_rule=dict(
                       cave="live 任意（EXP=live；stock 应为全零，允许旧包残留）",
                       hook="live ∈ {stock 原字, 本包 b 编码}",
                       exp_note="EXP = 现场 live 值（门禁校验通过后回填）；NEW = 本包字节"),
                   ),
        judge=judge_meta,
        evidence_refs=dict(
            doc="work/s9port/open/deep_s9_descriptor.md",
            format="work/s9port/open/deep_desc_format.md",
            v54="work/s9port/probe/v54/（Begin thunk 探针）",
            v55="work/s9port/probe/v55/（End 探针）",
        ),
        sha256=dict(
            new=hashlib.sha256(NEW).hexdigest(),
            caves={k: hashlib.sha256(v).hexdigest() for k, v in cave_bins.items()},
            desc=hashlib.sha256(desc_bytes).hexdigest(),
        ),
    )
    (HERE / "build_v56.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print("  build_v56.json %d B" % (HERE / "build_v56.json").stat().st_size)
    print("\n=== 汇总 ===")
    print("  cave: %s" % ", ".join("%s %dB@file %#x" % (k, v["len"], v["file"])
                                  for k, v in caves.items()))
    print("  hook: %s" % ", ".join("%s file %#x %s->%s" % (k, v["file"], v["orig_le"],
                                                           v["new_le"])
                                  for k, v in HOOKS.items()))
    print("  NEW=%dB NDESC=%d 洞写 0x500..0x83F  MB_FLAGS=1" % (len(NEW), len(descs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

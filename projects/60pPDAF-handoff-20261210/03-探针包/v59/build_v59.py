#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v59.py -- v5.9「End 前重填 PAS 描述符」构建（纯离线；不连相机/不碰 USB/不跑 gate）

目标（◆ 真机实测 537 §十七）：60p 录制中 fill 函数把 msg memcpy 到 record+0x1C68
（u32[+0x1C6C]=msg+4 非 0），但随后 Begin `memset(record,0,0x22B8)`（file 0xD3B518）
把描述符清掉；End 侧 `file 0xD40758` 读到 +0x1C6C 恒 0 ⇒ param+0x90=NULL。
本包在 End 读取描述符前重填：

  ① cave_fill（替换 v5.6 fill cave 内容，hook 站点 file 0x8CB1B0 不动）
     - file 0x1B80（= v5.6 cave_fill 原位，VA 0x1_1CA37B80 / PA 0x4_1CA37B80，≤0x80B）
     - 入口即 fill thunk：把 x0(msg) 存全局槽 VA 0x1_1A000F00，fill_count++，dc civac+dsb ish，
       尾 b 写者 file 0xD4BB90（VA 0x1_1D781B90）。不破坏 x0/x1/x2/x30。
  ② cave_end（新 cave；hook 站点 file 0xD40758 由 v5.5 b 改为本包 b）
     - file 0x2400（stock 零区 0x2360..0x2F00 内，VA 0x1_1CA38400 / PA 0x4_1CA38400，≤0x180B）
     - 保存 x0-x8/x10-x18/x30/NZCV → 取 msg → 守卫 → 若 [x24+0x1C6C]==0 且 msg 有效，
       bl memcpy(file 0xD4BC 处原调用同一 veneer VA 0x1_1CA370A4) 重填 0x120B
       → 采样 → 恢复 → mov x9,#0x1c68 → b 原 next VA 0x1_1D77675C
  ③ hook_end：file 0xD40758 4B `mov x9,#0x1c68` → `b cave_end`

  共 3 desc（fill hook 不动，只换 cave 内容）；NEW <= 0x400；MB_FLAGS=1。

运行：.venv-mac/bin/python work/s9port/probe/v59/build_v59.py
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

# ---------------- 地址常量（◆ 静态结论；file = VA - APP_VA；PA = VA + 0x3_00000000） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILL_FILE = 0x1B80          # = v5.6 cave_fill 原位（hook 站点 file 0x8CB1B0 的目标）
CAVE_FILL_LIMIT = 0x80
CAVE_END_FILE = 0x2400           # stock 零区 0x2360..0x2F00（避开 v5.8 cave 尾 0x2350）
CAVE_END_LIMIT = 0x180
CAVE_END_ZONE = (0x2360, 0x2F00)

HOOK_END_FILE = 0xD40758         # End 函数（file 0xD3F920）描述符判定现场
HOOK_END_STOCK = 0xD2838D09      # mov x9, #0x1c68（◆ 镜像原字）
HOOK_END_NEXT_FILE = 0xD4075C    # add x0, x24, x9
HOOK_FILL_FILE = 0x8CB1B0        # fill thunk 入口（v5.9 不 patch，仅作依赖门禁）
HOOK_FILL_STOCK = 0x14120278     # b #0xD4BB90
WRITER_FILE = 0xD4BB90           # 填充写者实现入口（cave_fill 尾 b 目标）
MEMCPY_VA_OFF = 0x10A4           # file 0x10A4 = app 的 memcpy veneer（写者 0xD4BCCC bl 同一目标）
MEMCPY_LEN = 0x120
REC_DESC_OFF = 0x1C68
REC_GATE_OFF = 0x1C6C

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
MSG_SLOT = 0xF00                 # 全局槽：最新 fill 消息指针（cave_fill 写 / cave_end 读）
FILL_COUNT = 0xF14               # cave_fill 计数（辅助判读「fill 本 boot 是否跑过」）

# v5.6 fill cave（本包 cave_fill 替换其内容）——构建时从上游包读取首段作为 live 门禁期望
V56_CAVE_FILL = HERE.parent / "v56" / "cave_fill.bin"
V55_BUILD_JSON = HERE.parent / "v55" / "build_v55.json"
V56_BUILD_JSON = HERE.parent / "v56" / "build_v56.json"

# ---------------- 洞字段布局（cave_end；PA 0x4_1A000000，只写 0xF00..0xFFF） ----------------
IDX = dict(
    msg=MSG_SLOT,                # u64 全局槽（cave_fill 写）
    magic=0xF08,                 # u32 = 0xC9C9（cave_end 最先落盘）
    count=0xF0C,                 # u32++（cave_end）
    idx=0xF10,                   # u32 = count & 7
    fill_count=FILL_COUNT,       # u32++（cave_fill）
    flags=0xF20,                 # 8 x u32：bit0 = 本样本执行了 memcpy
    rec=0xF40,                   # 8 x u64：x24（record）
    gate_before=0xF80,           # 8 x u32：u32[x24+0x1C6C]（重填前）
    gate_after=0xFA0,            # 8 x u32：u32[x24+0x1C6C]（重填后）
    msg_used=0xFC0,              # 8 x u64：本样本取到的 msg
    write_min=0xF00,
    write_max=0x1000,
)
MAGIC_END = 0xC9C9
IDX_MASK = 7

# ---------------- 站点原字节上下文（构建断言，防镜像漂移；◆ 镜像逐字） ----------------
HOOK_CTX_END = [
    (0xD40754, 0xF9004420, "str x0,[x1,#0x88]（前一条记录槽 +0x88）"),
    (0xD40758, 0xD2838D09, "mov x9,#0x1c68  <- hook_end 站点"),
    (0xD4075C, 0x8B090300, "add x0,x24,x9    <- 原 next"),
    (0xD40760, 0xB95C6F02, "ldr w2,[x24,#0x1c6c]"),
    (0xD40764, 0x7100005F, "cmp w2,#0"),
    (0xD40768, 0x9A9F1000, "csel x0,x0,xzr,ne"),
    (0xD4076C, 0xF9004820, "str x0,[x1,#0x90]"),
]
HOOK_CTX_FILL = [
    (0x8CB1A0, 0x1411FE90, "b #0xD4ABE0"),
    (0x8CB1A4, 0x00000000, "udf"),
    (0x8CB1AC, 0x00000000, "udf"),
    (0x8CB1B0, 0x14120278, "b #0xD4BB90  <- fill hook（v5.9 不动）"),
    (0x8CB1B4, 0x00000000, "udf（原 next，不可达）"),
    (0x8CB1BC, 0x00000000, "udf"),
    (0x8CB1C0, 0x141203DC, "b #0xD4C130"),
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


def enc_bl(pc, target):
    assert pc & 3 == 0 and target & 3 == 0
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x94000000 | (imm & 0x03FFFFFF)


def dec_b_target(pc, word):
    assert (word & 0xFC000000) == 0x14000000, hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def dec_bl_target(pc, word):
    assert (word & 0xFC000000) == 0x94000000, hex(word)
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
# 约定：cave_fill 只用 x10/x11 scratch、不动 SP、不写 x0-x8/x9/x12-x30；
#       cave_end 栈帧 0xA0 保存 x0-x8/x10-x18/x30 + NZCV（x9 仅作 NZCV 中转，最后按原语义置 0x1C68）。
ADRP_MAGIC = 0xDEAD0000
BR_MAGIC = 0xBEEF0000

ASM_FILL = r"""
.text
.global _start
_start:
    .word   0xDEAD000A                  /* adrp x10, 洞页（build 编码） */
    str     x0, [x10, #0xF00]           /* 全局槽 = 最新 fill msg 指针 */
    ldr     w11, [x10, #0xF14]
    add     w11, w11, #1
    str     w11, [x10, #0xF14]          /* fill_count++（辅助判读 fill 是否跑过） */
    add     x11, x10, #0xF00
    dc      civac, x11
    dsb     ish                         /* msg/fill_count 落 PoC */
    .word   0xBEEF0000                  /* b 写者 file 0xD4BB90（尾 b，x0/x1/x2/x30 原样） */
"""

ASM_END = r"""
.text
.global _start
_start:
    /* ---- 保存 memcpy 会破坏的寄存器（x19-x29 由 ABI 保证，x24 不保存） ---- */
    stp     x0, x1, [sp, #-0xA0]!
    stp     x2, x3, [sp, #0x10]
    stp     x4, x5, [sp, #0x20]
    stp     x6, x7, [sp, #0x30]
    stp     x8, x10, [sp, #0x40]
    stp     x11, x12, [sp, #0x50]
    stp     x13, x14, [sp, #0x60]
    stp     x15, x16, [sp, #0x70]
    stp     x17, x18, [sp, #0x80]
    str     x30, [sp, #0x90]
    mrs     x9, nzcv
    str     x9, [sp, #0x98]             /* NZCV 存栈（x9 过 bl 会被 clobber） */
    /* ---- 洞采样头：magic/count 最先落盘 ---- */
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    movz    w11, #0xC9C9
    str     w11, [x10, #0xF08]          /* magic */
    ldr     w11, [x10, #0xF0C]
    add     w11, w11, #1
    str     w11, [x10, #0xF0C]          /* count++ */
    and     w12, w11, #7                /* idx = count & 7 */
    str     w12, [x10, #0xF10]          /* idx */
    add     x11, x10, #0xF08
    dc      civac, x11
    dsb     ish
    /* ---- 无条件样本：x24 / flag 初值 0 / msg_used ---- */
    add     x13, x10, #0xF40
    add     x13, x13, x12, lsl #3
    str     x24, [x13]                  /* rec[idx] = x24 */
    add     x13, x10, #0xF20
    add     x13, x13, x12, lsl #2
    str     wzr, [x13]                  /* flags[idx] = 0（未重填） */
    ldr     x13, [x10, #0xF00]          /* msg = 全局槽（cave_fill 写） */
    add     x14, x10, #0xFC0
    add     x14, x14, x12, lsl #3
    str     x13, [x14]                  /* msg_used[idx] = msg */
    /* ---- 守卫 1：msg 在 app 区（(msg>>28)==0x11） ---- */
    lsr     x14, x13, #28
    cmp     x14, #0x11
    b.ne    .Ldone
    /* ---- 守卫 2：x24(record) 在 app 区 ---- */
    lsr     x14, x24, #28
    cmp     x14, #0x11
    b.ne    .Ldone
    /* ---- 守卫 3：msg+4 非 0（消息有效，与写者 0xD4BBE4 门一致） ---- */
    ldr     w15, [x13, #4]
    cbz     w15, .Ldone
    /* ---- 门：record+0x1C6C 为 0 才重填；采样 before ---- */
    ldr     w15, [x24, #0x1C6C]
    add     x14, x10, #0xF80
    add     x14, x14, x12, lsl #2
    str     w15, [x14]                  /* gate_before[idx] */
    cbnz    w15, .Ldone                 /* 已非 0 ⇒ 描述符已在，不重填 */
    /* ---- 重填：memcpy(x24+0x1C68, msg, 0x120)（与写者 0xD4BCCC 同一 veneer） ---- */
    mov     x1, #0x1c68
    add     x0, x24, x1
    mov     x1, x13
    mov     x2, #0x120
    .word   0xBEEF0001                  /* bl memcpy VA 0x1_1CA370A4（build 编码） */
    /* ---- bl 后 scratch 全变 ⇒ 重新 adrp + 重载 idx；flag=1 / gate_after ---- */
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    ldr     w12, [x10, #0xF10]          /* idx */
    add     x14, x10, #0xF20
    add     x14, x14, x12, lsl #2
    mov     w15, #1
    str     w15, [x14]                  /* flags[idx] = 1（已重填） */
    ldr     w15, [x24, #0x1C6C]
    add     x14, x10, #0xFA0
    add     x14, x14, x12, lsl #2
    str     w15, [x14]                  /* gate_after[idx] */
.Ldone:
    /* ---- flush 洞 0xF00..0xFFF（4 行） ---- */
    .word   0xDEAD000A                  /* adrp x10, 洞页 */
    add     x13, x10, #0xF00
    add     x14, x10, #0x1000
.Lflush:
    dc      civac, x13
    add     x13, x13, #0x40
    cmp     x13, x14
    b.lo    .Lflush
    dsb     ish
    /* ---- 恢复寄存器 / NZCV ---- */
    ldr     x9, [sp, #0x98]
    ldr     x30, [sp, #0x90]
    ldp     x17, x18, [sp, #0x80]
    ldp     x15, x16, [sp, #0x70]
    ldp     x13, x14, [sp, #0x60]
    ldp     x11, x12, [sp, #0x50]
    ldp     x8, x10, [sp, #0x40]
    ldp     x6, x7, [sp, #0x30]
    ldp     x4, x5, [sp, #0x20]
    ldp     x2, x3, [sp, #0x10]
    ldp     x0, x1, [sp], #0xA0
    msr     nzcv, x9
    /* ---- 尾：原指令语义 + 原 next ---- */
    mov     x9, #0x1c68
    .word   0xBEEF0000                  /* b 原 next VA 0x1_1D77675C */
"""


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


def patch_words(code, base_va, adrp_targets, b_target, bl_target=None):
    """占位符 → 真实编码。adrp 占位 0xDEAD00xx（tag=(w>>8)&0xFF, rd=w&0x1F）；
    b 占位 0xBEEF0000；bl 占位 0xBEEF0001。"""
    out = bytearray(code)
    na = nb = nbl = 0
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
            if tag == 0:
                struct.pack_into("<I", out, i, enc_b(pc, b_target))
                nb += 1
            elif tag == 1 and bl_target is not None:
                struct.pack_into("<I", out, i, enc_bl(pc, bl_target))
                nbl += 1
            else:
                raise SystemExit("bad BR_MAGIC tag %d" % tag)
    assert nb == 1, nb
    assert nbl == (1 if bl_target is not None else 0), nbl
    return bytes(out), na


# ---------------------------------------------------------------- 指令级静态审计
def _cs():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    return md


def _ops_names(ins):
    return [i.op_str for i in ins.operands]


def audit_fill(code, cave_va, hole_va, writer_va):
    from capstone.arm64_const import ARM64_OP_MEM, ARM64_OP_REG, ARM64_OP_IMM
    md = _cs()
    insns = list(md.disasm(code, cave_va))
    assert len(insns) * 4 == len(code)
    adrps, writes, dcs, dsbs, branches = [], [], 0, 0, []
    for ins in insns:
        if ins.mnemonic == "adrp":
            adrps.append((ins.address, dec_adrp_target(ins.address, struct.unpack_from("<I", ins.bytes, 0)[0]),
                          ins.op_str.split(",")[0].strip()))
            continue
        if ins.mnemonic in ("str", "stp"):
            mem = [o for o in ins.operands if o.type == ARM64_OP_MEM]
            if mem:
                m = mem[0].mem
                assert m.base != 0
                writes.append((ins.address - cave_va, ins.mnemonic))
        if ins.mnemonic == "dc":
            dcs += 1
        if ins.mnemonic == "dsb":
            dsbs += 1
        if ins.mnemonic in ("b", "bl"):
            branches.append((ins.address, ins.mnemonic, ins.op_str))
    # 1 个 adrp = 洞页，rd=x10；无栈写（不碰 sp）；不写 x0/x30；尾 b 目标 = writer
    assert len(adrps) == 1 and adrps[0][1] == hole_va and adrps[0][2] == "x10", adrps
    assert not any("sp" in i.op_str for i in insns), "fill cave 不得碰 SP"
    assert len(branches) == 1 and branches[0][1] == "b"
    tail = dec_b_target(branches[0][0], struct.unpack_from("<I", code, len(code) - 4)[0])
    assert tail == writer_va, hex(tail)
    # 写面白名单：只写 0xF00（u64 msg 槽）与 0xF14（u32 fill_count）
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    assert texts[1].replace("0xF00", "0xf00") == "str x0, [x10, #0xf00]", texts[1]
    assert "str w11, [x10, #0xf14]" in [t.replace("0xF14", "0xf14") for t in texts], texts
    assert not any(t.startswith(("stp", "strb", "strh")) for t in texts), texts
    return dict(insn=len(insns), code_len=len(code), adrp_pages=[hex(hole_va)],
                adrp_reg="x10", dc_civac=dcs, dsb=dsbs, text=texts,
                tail_b=hex(writer_va))


def audit_end(code, cave_va, hole_va, next_va, memcpy_va):
    from capstone.arm64_const import ARM64_OP_MEM
    md = _cs()
    insns = list(md.disasm(code, cave_va))
    assert len(insns) * 4 == len(code)
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    adrp_pages = set()
    dc = dsb = bl = 0
    store_offs = []
    loads = []
    frame_lo = frame_hi = None
    bl_target = None
    for ins in insns:
        w = struct.unpack_from("<I", ins.bytes, 0)[0]
        if ins.mnemonic == "adrp":
            adrp_pages.add(dec_adrp_target(ins.address, w))
        if ins.mnemonic == "dc":
            dc += 1
        if ins.mnemonic == "dsb":
            dsb += 1
        if ins.mnemonic == "bl":
            bl += 1
            bl_target = dec_bl_target(ins.address, w)
        # 栈帧：stp pre-index -0xA0 / ldp post-index +0xA0
        if ins.mnemonic == "stp" and "[sp, #-0xa0]!" in ins.op_str:
            frame_lo = 0xA0
        if ins.mnemonic == "ldp" and "[sp], #0xa0" in ins.op_str:
            frame_hi = 0xA0
        if ins.mnemonic == "str":
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    disp = o.mem.disp
                    store_offs.append(disp)
        if ins.mnemonic in ("ldr", "ldp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    loads.append((hex(ins.address - cave_va), o.mem.disp, ins.op_str))
    assert adrp_pages == {hole_va}, adrp_pages
    assert frame_lo == frame_hi == 0xA0, (frame_lo, frame_hi)
    assert bl == 1 and bl_target == memcpy_va, (bl, hex(bl_target) if bl_target else None)
    assert len(insns) <= CAVE_END_LIMIT // 4
    # 尾 b
    assert insns[-1].mnemonic == "b"
    tail = dec_b_target(insns[-1].address, struct.unpack_from("<I", code, len(code) - 4)[0])
    assert tail == next_va, hex(tail)
    # 保存/恢复配对（文本级）
    saved = [t for t in texts if t.startswith("stp x0, x1") or t.startswith("ldp x0, x1")]
    assert any("stp x0, x1, [sp, #-0xa0]!" in t for t in texts), texts[:3]
    assert any("ldp x0, x1, [sp], #0xa0" in t for t in texts), texts[-5:]
    assert any("mrs x9, nzcv" in t for t in texts) and any("msr nzcv, x9" in t for t in texts)
    assert any(t == "mov x9, #0x1c68" for t in texts), texts[-3:]
    assert dc >= 2 and dsb >= 2, (dc, dsb)
    return dict(insn=len(insns), code_len=len(code), adrp_pages=[hex(p) for p in sorted(adrp_pages)],
                dc_civac=dc, dsb=dsb, bl_target=hex(memcpy_va), tail_b=hex(next_va),
                sp_frame=0xA0, text=texts, store_disps=store_offs, loads=loads)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 站点原字节断言（◆ 镜像） ----
    for f, w, note in HOOK_CTX_END + HOOK_CTX_FILL:
        got = struct.unpack_from("<I", img, f)[0]
        assert got == w, "image drift @%#x: %#x vs %#x (%s)" % (f, got, w, note)

    # ---- stock 零区断言（cave 选址） ----
    z0, z1 = CAVE_END_ZONE
    assert not any(img[z0:z1]), "cave_end 选址非 stock 零"
    filler = img[CAVE_FILL_FILE:CAVE_FILL_FILE + 0x100]
    assert not any(filler), "cave_fill 选址非 stock 零（镜像）"
    # 避开历史 cave（stock 零区已被占的部分）
    HIST = {
        "v5.4 cave": (0x1DC0, 0x1E84),
        "v5.5 cave": (0x1E90, 0x1F6C),
        "v5.6 cave_fill": (0x1B80, 0x1C34),
        "v5.6 cave_gateA": (0x1C40, 0x1CDC),
        "v5.6 cave_gateB": (0x1CE0, 0x1D5C),
        "v5.7 cave_d": (0x1F80, 0x2014),
        "v5.7 cave_e": (0x2040, 0x20B8),
        "v5.8 merged": (0x2100, 0x2350),
    }
    assert all(z0 >= e for s, e in HIST.values() if s < 0x2351), "zero zone 起址太靠前"

    # ---- 上游 live 期望（v5.6 fill cave 首段 / v5.5 hook b / v5.6 fill hook b） ----
    old_fill = V56_CAVE_FILL.read_bytes() if V56_CAVE_FILL.exists() else b""
    assert len(old_fill) == 180, len(old_fill)
    j55 = json.loads(V55_BUILD_JSON.read_text()) if V55_BUILD_JSON.exists() else {}
    j56 = json.loads(V56_BUILD_JSON.read_text()) if V56_BUILD_JSON.exists() else {}
    prev_hook_end = bytes.fromhex(j55["hook"]["new_le"]) if j55 else (0x17CB05CE).to_bytes(4, "little")
    prev_hook_fill = bytes.fromhex(j56["hooks"]["fill"]["new_le"]) if j56 else (0x17DCDA74).to_bytes(4, "little")

    cave_fill_va = APP_VA + CAVE_FILL_FILE
    cave_end_va = APP_VA + CAVE_END_FILE
    hook_end_va = APP_VA + HOOK_END_FILE
    hook_end_next_va = APP_VA + HOOK_END_NEXT_FILE
    writer_va = APP_VA + WRITER_FILE
    memcpy_va = APP_VA + MEMCPY_VA_OFF

    # ---- 汇编 + 编码 ----
    raw_fill = assemble(ASM_FILL)
    fill_code, na_f = patch_words(raw_fill, cave_fill_va, {0: HOLE["va"]}, writer_va)
    raw_end = assemble(ASM_END)
    end_code, na_e = patch_words(raw_end, cave_end_va, {0: HOLE["va"]}, hook_end_next_va,
                                 bl_target=memcpy_va)
    assert len(fill_code) <= CAVE_FILL_LIMIT, (len(fill_code), CAVE_FILL_LIMIT)
    assert len(end_code) <= CAVE_END_LIMIT, (len(end_code), CAVE_END_LIMIT)
    assert CAVE_FILL_FILE + len(fill_code) <= 0x1C40, "cave_fill 越入 v5.6 gateA cave"
    assert CAVE_END_FILE + len(end_code) <= 0x2F00, "cave_end 越出 stock 零区"

    # ---- 站点新字 ----
    hook_end_new = enc_b(hook_end_va, cave_end_va)
    assert dec_b_target(hook_end_va, hook_end_new) == cave_end_va
    # 交叉校验：v5.5 b = prev_hook_end
    assert enc_b(hook_end_va, APP_VA + 0x1E90).to_bytes(4, "little") == prev_hook_end, \
        "v5.5 hook b 交叉校验失败"
    # 交叉校验：v5.6 fill hook b 目标 = cave_fill 原位
    hook_fill_va = APP_VA + HOOK_FILL_FILE
    assert dec_b_target(hook_fill_va, int.from_bytes(prev_hook_fill, "little")) == cave_fill_va

    # ---- capstone 审计 ----
    audit = dict(fill=audit_fill(fill_code, cave_fill_va, HOLE["va"], writer_va),
                 end=audit_end(end_code, cave_end_va, HOLE["va"], hook_end_next_va, memcpy_va))

    # ---- 落盘 cave bin + payload ----
    (HERE / "cave_fill.bin").write_bytes(fill_code)
    (HERE / "cave_end.bin").write_bytes(end_code)
    NEW = fill_code + end_code + hook_end_new.to_bytes(4, "little")
    (HERE / "payload_new.bin").write_bytes(NEW)
    descs = [
        dict(i=0, name="cave_fill", kind="cave_fill", file=CAVE_FILL_FILE,
             va=cave_fill_va, pa=APP_PA + CAVE_FILL_FILE, len=len(fill_code), src_off=0,
             stock_zero=False,
             prev_live_le=old_fill[:len(fill_code)].hex(),
             exp_gate="live ∈ {stock 全零, v5.6 cave_fill 首段（本包替换）, 本包 cave_fill.bin}",
             note="替换 v5.6 fill cave 内容；fill hook file 0x8CB1B0 不动"),
        dict(i=1, name="cave_end", kind="cave_end", file=CAVE_END_FILE,
             va=cave_end_va, pa=APP_PA + CAVE_END_FILE, len=len(end_code),
             src_off=len(fill_code), stock_zero=True,
             prev_live_le=("00" * len(end_code)),
             exp_gate="live ∈ {stock 全零, 本包 cave_end.bin}",
             note="End 前重填 cave；hook_end 新 b 指到这里"),
        dict(i=2, name="hook_end", kind="hook_end", file=HOOK_END_FILE,
             va=hook_end_va, pa=APP_PA + HOOK_END_FILE, len=4,
             src_off=len(fill_code) + len(end_code),
             prev_live_le=prev_hook_end.hex(),
             exp_gate="live ∈ {stock 098d83d2, v5.5 b ce05cb17, 本包 b}",
             note="file 0xD40758 mov x9,#0x1c68 → b cave_end"),
    ]
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    (HERE / "payload_desc.bin").write_bytes(DESC)

    meta = dict(
        version="v5.9", name="End 前重填 PAS 描述符（route B）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin 与 v5.4-v5.8 上游包；未连相机/未碰 USB/未跑 gate",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - APP_VA；PA = VA + 0x3_00000000"),
        caves=dict(
            fill=dict(file=CAVE_FILL_FILE, va=hex(cave_fill_va), pa=hex(APP_PA + CAVE_FILL_FILE),
                      len=len(fill_code), insn=audit["fill"]["insn"], limit=hex(CAVE_FILL_LIMIT),
                      sha256=hashlib.sha256(fill_code).hexdigest(),
                      site="v5.6 fill cave 原位（hook file 0x8CB1B0 现 b 0x1_1CA37B80）"),
            end=dict(file=CAVE_END_FILE, va=hex(cave_end_va), pa=hex(APP_PA + CAVE_END_FILE),
                     len=len(end_code), insn=audit["end"]["insn"], limit=hex(CAVE_END_LIMIT),
                     sha256=hashlib.sha256(end_code).hexdigest(),
                     stock_zero_span=[hex(CAVE_END_ZONE[0]), hex(CAVE_END_ZONE[1])]),
        ),
        hooks=dict(
            end=dict(name="end_pas_desc_gate", file=HOOK_END_FILE, site_va=hex(hook_end_va),
                     site_pa=hex(APP_PA + HOOK_END_FILE), orig_word=hex(HOOK_END_STOCK),
                     orig_le=(HOOK_END_STOCK).to_bytes(4, "little").hex(),
                     orig_asm="mov x9, #0x1c68",
                     prev_live_le=prev_hook_end.hex(),
                     prev_live_note="v5.5 b → cave 0x1E90（当前 DRAM 期望）",
                     new_word=hex(hook_end_new),
                     new_le=hook_end_new.to_bytes(4, "little").hex(),
                     new_asm="b #%#x" % cave_end_va,
                     target_va=hex(cave_end_va),
                     next_file=HOOK_END_NEXT_FILE, next_va=hex(hook_end_next_va),
                     next_word=hex(struct.unpack_from("<I", img, HOOK_END_NEXT_FILE)[0]),
                     context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in HOOK_CTX_END],
                     replay_mode="none（hook 不重放原指令；cave 尾以语义 mov x9,#0x1c68 + b 原 next 等价）"),
            fill=dict(name="fill_thunk_entry（v5.9 不 patch，依赖门禁）", file=HOOK_FILL_FILE,
                      site_va=hex(hook_fill_va), site_pa=hex(APP_PA + HOOK_FILL_FILE),
                      stock_word=hex(HOOK_FILL_STOCK),
                      stock_le=HOOK_FILL_STOCK.to_bytes(4, "little").hex(),
                      prev_live_le=prev_hook_fill.hex(),
                      prev_live_note="v5.6 b → cave_fill 0x1B80（当前 DRAM 期望；无则本包不生效）",
                      target_va=hex(cave_fill_va),
                      context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in HOOK_CTX_FILL]),
        ),
        hole=dict(va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
                  write_range=[IDX["write_min"], IDX["write_max"]],
                  layout=[
                      dict(off="0xF00", size=8, writer="cave_fill",
                           field="msg", note="最新 fill 消息指针全局槽（cave_end 读）"),
                      dict(off="0xF08", size=4, writer="cave_end", field="magic=0xC9C9"),
                      dict(off="0xF0C", size=4, writer="cave_end", field="count++（idx=count&7，首次写组 1）"),
                      dict(off="0xF10", size=4, writer="cave_end", field="idx"),
                      dict(off="0xF14", size=4, writer="cave_fill", field="fill_count++"),
                      dict(off="0xF20..0xF3F", size=32, writer="cave_end",
                           field="flags[8] u32：bit0=本样本执行 memcpy"),
                      dict(off="0xF40..0xF7F", size=64, writer="cave_end", field="rec[8] u64 = x24"),
                      dict(off="0xF80..0xF9F", size=32, writer="cave_end",
                           field="gate_before[8] u32 = u32[x24+0x1C6C]"),
                      dict(off="0xFA0..0xFBF", size=32, writer="cave_end",
                           field="gate_after[8] u32 = u32[x24+0x1C6C]"),
                      dict(off="0xFC0..0xFFF", size=64, writer="cave_end", field="msg_used[8] u64"),
                  ]),
        addresses=dict(
            writer=dict(file=WRITER_FILE, va=hex(writer_va)),
            memcpy_veneer=dict(file=MEMCPY_VA_OFF, va=hex(memcpy_va),
                               note="app 的 memcpy veneer（写者 file 0xD4BCCC bl 同一目标）"),
            record_desc_off=REC_DESC_OFF, record_gate_off=REC_GATE_OFF,
            msg_runtime_sample="0x1_16EA62D8（v5.6/v5.7 实测）",
        ),
        audit=audit,
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x1000)],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v59.py：读 live 填 EXP（EXP=live）；3 desc 门禁通过后 ARM"),
        judge=dict(
            primary=["REFILL_NOT_RUN（End cave 跑过但无样本重填 → 看 msg/fill_count/守卫）",
                     "REFILL_RAN（任一有效样本 gate_after != 0 / flags bit0=1）"],
            flags=["EVENT_ON = 事件 A6658 bit1（v5.4 Begin 洞 0x240 区；无样本则只读当前 u32）"],
        ),
    )
    (HERE / "build_v59.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("=== v5.9 build OK ===")
    print("  cave_fill file %#06x len %dB insn %d" % (CAVE_FILL_FILE, len(fill_code), audit["fill"]["insn"]))
    print("  cave_end  file %#06x len %dB insn %d" % (CAVE_END_FILE, len(end_code), audit["end"]["insn"]))
    print("  hook_end  %#08x: %s -> %s  (LE %s)" % (HOOK_END_FILE,
          (HOOK_END_STOCK).to_bytes(4, "little").hex(), hook_end_new.to_bytes(4, "little").hex(),
          hook_end_new.to_bytes(4, "little").hex()))
    print("  NEW=%dB  descs=%d  NEW sha=%s" % (len(NEW), len(descs), hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    # 自检摘要
    assert len(descs) <= 8 and len(NEW) <= 0x400
    for d in descs:
        assert 0x4_10000000 <= d["pa"] < 0x4_30000000
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A001000 / MB_FLAGS=1")


if __name__ == "__main__":
    main()

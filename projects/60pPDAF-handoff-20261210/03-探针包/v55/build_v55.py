#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v55.py -- v5.5「End 侧 record 描述符探针」构建（纯离线；不连相机/不碰 USB/不跑 gate）

背景（◆ 静态）：
  End 函数 file 0xD3F920 在 file 0xD40758 处判定 PAS 描述符：
    0xD40758 mov x9, #0x1c68
    0xD4075C add x0, x24, x9
    0xD40760 ldr w2, [x24, #0x1c6c]
    0xD40764 cmp w2, #0
    0xD40768 csel x0, x0, xzr, ne
    0xD4076C str x0, [x1, #0x90]     ; param+0x90 = record+0x1C68（仅当 +0x1C6C!=0）
  x24 = record 指针（池记录 0x22B8B，来自 Begin 0xD3B080 的 memcpy 目标）。
  Begin memcpy 只拷 plan 的 0xD20 字节；record+0x1C68/+0x1C6C 在 0xD20 之外、
  app 无写者 ⇒ 跨组件（RTOS）回填假设。本探针在 End 该现场采样 +0x1C68/+0x1C6C，
  这是"跨组件是否回填"的决定性证据（v5.4 只采 Begin 侧，采不到这两个字段）。

构建内容：
  · cave（clang 汇编）放 file 0x1E90（v5.4 cave 占 0x1DC0..0x1E84，0x1E90..0x2000 空闲，
    构建断言 stock 全零）；长度 <= 0x100（实际 220B = 0xDC）；
  · hook 站点 file 0xD40758（原字 = mov x9,#0x1c68，构建断言）→ b cave；
  · cave 逻辑：
      stp x10..x17 保存到 [sp,#-0x40]! 帧（只用 x10-x17 作 scratch；
      x0-x8 / x10-x17 / x20-x24 / x30 / SP 全部保持，x9 按原指令语义置 0x1C68）；
      洞 VA 0x1_1A000000：0x300 magic=0xB9B9（先写 + dc civac + dsb ish）、0x304 count++、
      idx=count&7；0x340+idx*8=x24（record 指针）；
      仅当 x24 ∈ [0x1_0F000000, 0x1_40000000) 才 deref：
        0x380+idx*4=u32[rec+0x1C68]；0x3A0+idx*4=u32[rec+0x1C6C]；
        0x3C0+idx*4=u32[rec+0xC98]； 0x3E0+idx*4=u32[rec+0xCA4]；
        0x400+idx*4=u32[rec+0x22B0]；
      0x420+idx*4=u32[VA 0x1_160B6658]（事件 A6658，无条件）；
      flush 洞 0x300..0x43F（5 行 × 0x40 dc civac + dsb ish）；
      恢复 scratch；mov x9,#0x1c68（原指令语义）；b next（file 0xD4075C）。
  · 生成 build_v55.json（cave/hook/洞字段表/原字节/staging 计划/判读规则）。

地址注意（勘误）：任务行文写 next = 0x1_1D3075C，但按 app base VA 0x1_1CA36000 + file 0xD4075C
  实际 = 0x1_1D77675C（hook 站点 VA = 0x1_1D776758）。本构建一律由 file 偏移自动计算，
  hook/cave 的 b 编码与 JSON 里的 next_va 均为 0x1_1D77675C。

运行：.venv-mac/bin/python work/s9port/probe/v55/build_v55.py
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

CAVE2_FILE0 = 0x1E90
CAVE2_VA0 = APP_VA + CAVE2_FILE0                # 0x1_1CA37E90
CAVE2_PA0 = APP_PA + CAVE2_FILE0                # 0x4_1CA37E90
CAVE2_LIMIT = 0x100                             # 0x1E90+0x100=0x1F90 < 0x2000
CAVE2_AREA_END = 0x2000
V54_CAVE = (0x1DC0, 0x1E84)                     # 上一版占位，本包不得覆盖

HOOK = dict(
    name="end_pas_desc_gate", file=0xD40758,
    va=APP_VA + 0xD40758,                       # 0x1_1D776758
    pa=APP_PA + 0xD40758,                       # 0x4_1D776758
    orig_word=0xD2838D09, orig_le="098d83d2",   # mov x9, #0x1c68
    next_file=0xD4075C, next_va=APP_VA + 0xD4075C,   # 0x1_1D77675C
    next_word=0x8B090300,                       # add x0, x24, x9
)
# 站点上下文原字节（构建时断言，防镜像漂移）
HOOK_CTX = [
    (0xD40754, "204400f9", 0xF9004420),          # str x0, [x1, #0x88]
    (0xD40758, "098d83d2", 0xD2838D09),          # mov x9, #0x1c68   <- hook 站点
    (0xD4075C, "0003098b", 0x8B090300),          # add x0, x24, x9
    (0xD40760, "026f5cb9", 0xB95C6F02),          # ldr w2, [x24, #0x1c6c]
    (0xD40764, "5f000071", 0x7100005F),          # cmp w2, #0
    (0xD40768, "00109f9a", 0x9A9F1000),          # csel x0, x0, xzr, ne
    (0xD4076C, "204800f9", 0xF9004820),          # str x0, [x1, #0x90]
]
HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
EVENT = dict(va=0x1_160B6658, pa=0x4_160B6658)
EVENT_PAGE = EVENT["va"] & ~0xFFF

# record 范围检查（cave 内）
REC_MIN = 0x1_0F000000
REC_MAX = 0x1_40000000                          # 开区间

# 洞字段表（本包写入面）
IDX = dict(magic=0x300, count=0x304, rec=0x340,
           f1C68=0x380, f1C6C=0x3A0, fC98=0x3C0, fCA4=0x3E0, f22B0=0x400,
           event=0x420, flush_begin=0x300, flush_end=0x440)

# ---------------- cave 汇编（55 条 / 220B <= 0x100） ----------------
# 占位符：0xDEAD00.. = adrp（tag 0=洞页，tag 1=事件页）；0xBEEF0000 = b NEXT
ASM = r"""
.text
.global _start
_start:
    /* 0) 保存 scratch x10-x17 到 [sp,#-0x40]!；不动 x0-x8/x9/x18/x19/x20-x24/x30 */
    stp     x10, x11, [sp, #-0x40]!
    stp     x12, x13, [sp, #0x10]
    stp     x14, x15, [sp, #0x20]
    stp     x16, x17, [sp, #0x30]
    .word   0xDEAD000A                  /* adrp x10, 洞页 0x1_1A000000 */
    /* 1) magic + count++ 最先落盘，并立刻 dc civac + dsb ish */
    movz    w11, #0xB9B9
    str     w11, [x10, #0x300]
    ldr     w11, [x10, #0x304]
    add     w11, w11, #1
    str     w11, [x10, #0x304]
    and     w12, w11, #7               /* idx = count & 7 */
    add     x13, x10, #0x300
    dc      civac, x13
    dsb     ish
    /* 2) 0x340+idx*8 = x24（record 指针；无条件采样） */
    add     x14, x10, #0x340
    add     x14, x14, x12, lsl #3
    str     x24, [x14]
    /* 3) 范围检查 x24 ∈ [0x1_0F000000, 0x1_40000000) 才 deref */
    lsr     x15, x24, #28
    cmp     x15, #0x10
    b.lo    .Lskip
    cmp     x15, #0x14
    b.hs    .Lskip
    cmp     x15, #0x11
    b.hs    .Lderef
    lsr     x15, x24, #24               /* high==0x10：下界 0x1_0F000000 ⇒ x24>>24 == 0x10F */
    cmp     x15, #0x10F
    b.lo    .Lskip
.Lderef:
    add     x15, x10, x12, lsl #2       /* 洞 + idx*4 槽基 */
    ldr     w16, [x24, #0x1C68]         /* record+0x1C68（PAS 描述符首 4B） */
    str     w16, [x15, #0x380]
    ldr     w16, [x24, #0x1C6C]         /* record+0x1C6C（描述符门；!=0 ⇒ 描述符存在） */
    str     w16, [x15, #0x3A0]
    ldr     w16, [x24, #0xC98]          /* pas[0] 交叉核对（v5.4 只采 plan 侧） */
    str     w16, [x15, #0x3C0]
    ldr     w16, [x24, #0xCA4]          /* pas[1] 交叉核对 */
    str     w16, [x15, #0x3E0]
    ldr     w16, [x24, #0x22B0]         /* 池记录尾边界附近（记录大小 0x22B8 内） */
    str     w16, [x15, #0x400]
.Lskip:
    /* 4) 事件 A6658（固定只读面，无条件采样） */
    .word   0xDEAD010B                  /* adrp x11, 事件页 0x1_160B6000 */
    ldr     w16, [x11, #0x658]
    add     x15, x10, x12, lsl #2
    str     w16, [x15, #0x420]
    /* 5) flush 洞 0x300..0x43F（5 行 × 0x40）+ dsb ish */
    add     x16, x10, #0x300
    add     x17, x10, #0x440
.Lflush:
    dc      civac, x16
    add     x16, x16, #0x40
    cmp     x16, x17
    b.lo    .Lflush
    dsb     ish
    /* 6) 恢复 scratch / SP → mov x9,#0x1c68（原指令语义）→ b next（尾 b，不动 x30） */
    ldp     x16, x17, [sp, #0x30]
    ldp     x14, x15, [sp, #0x20]
    ldp     x12, x13, [sp, #0x10]
    ldp     x10, x11, [sp], #0x40
    mov     x9, #0x1C68
    .word   0xBEEF0000                  /* b next（file 0xD4075C） */
"""

ADRP_TARGETS = {0: HOLE["va"], 1: EVENT_PAGE}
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


def patch_words(code, base_va):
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
            assert (w & 0xFF) == 0
            struct.pack_into("<I", out, i, enc_b(pc, HOOK["next_va"]))
            nb += 1
    assert (na, nb) == (2, 1), (na, nb)
    return bytes(out)


# ---------------------------------------------------------------- 指令级静态审计
def audit_cave(code, cave_va):
    """capstone 逐指令审计：adrp 页 / 写白名单 / record deref 在范围检查后 / magic 最先 / 重放+尾 b。"""
    try:
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
        from capstone.arm64_const import ARM64_OP_MEM
    except ImportError:
        return dict(skipped="capstone missing")
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    ins = list(md.disasm(code, cave_va))
    assert len(ins) * 4 == len(code), (len(ins), len(code))

    pages = []
    memops = []               # (index, mnem, base_reg_name, disp, is_write)
    cond_branches = []        # (index, target_index)
    dc_idx = []
    dsb = 0
    for i, x in enumerate(ins):
        mn = x.mnemonic
        if mn == "adrp":
            pages.append(x.operands[1].imm)
        elif mn == "dc":
            dc_idx.append(i)
        elif mn == "dsb":
            dsb += 1
        elif mn.startswith("b."):
            tgt = x.operands[0].imm
            assert cave_va <= tgt < cave_va + len(code), ("branch out", hex(tgt))
            cond_branches.append((i, (tgt - cave_va) // 4))
        for op in x.operands:
            if op.type == ARM64_OP_MEM:
                memops.append((i, mn, x.reg_name(op.mem.base), op.mem.disp,
                               bool(mn.startswith("st"))))

    assert len(pages) == 2 and sorted(pages) == sorted(ADRP_TARGETS.values()), pages
    assert len(dc_idx) == 2 and dsb == 2, (dc_idx, dsb)   # 早 flush 1 条 + flush 循环 1 条（跑 5 次）
    assert len(cond_branches) == 5, cond_branches          # 4 范围检查 + 1 flush 循环
    last_range_branch = cond_branches[3][0]
    assert cond_branches[-1][1] < cond_branches[-1][0], "flush 回跳必须在 cave 内"

    hole_writes, hole_reads, rec_reads, sp_ops, ev_reads = [], [], [], [], []
    rec_slot_writes = []
    for i, mn, base, disp, isw in memops:
        if base == "sp":
            sp_ops.append((i, mn, disp, isw))
        elif base == "x24":
            assert not isw, (i, mn)
            rec_reads.append((i, disp & 0xFFFFFFFF))
        elif base == "x11":
            assert not isw and disp == 0x658, (i, mn, hex(disp))
            ev_reads.append((i, disp))
        elif base == "x10":
            if isw:
                hole_writes.append((i, disp & 0xFFFFFFFF))
            else:
                assert disp == 0x304, (i, mn, hex(disp))   # 读 count
                hole_reads.append((i, disp))
        elif base == "x14":
            assert isw and disp == 0, (i, mn, hex(disp))
            rec_slot_writes.append((i, disp))       # x14 = 洞+0x340+idx*8
        elif base == "x15":
            assert isw, ("unexpected read", i, mn)
            hole_writes.append((i, disp & 0xFFFFFFFF))
        else:
            raise AssertionError("unexpected base %s at %s" % (base, mn))

    # 栈帧：4 个 stp（-0x40/0x10/0x20/0x30）+ 4 个 ldp（0x30/0x20/0x10/-0x40）
    assert [o for _, _, o, w in sp_ops if w] == [-0x40, 0x10, 0x20, 0x30], sp_ops
    assert [o for _, _, o, w in sp_ops if not w] == [0x30, 0x20, 0x10, 0], sp_ops
    assert ins[0].op_str == "x10, x11, [sp, #-0x40]!", ins[0].op_str
    assert ins[sp_ops[-1][0]].op_str == "x10, x11, [sp], #0x40", sp_ops[-1]
    # 内存操作总数：4 stp + 3（magic/count）+ 1（record 槽）+ 10（5 对 rec ldr/str）
    #              + 1 事件 ldr + 1 事件 str + 4 ldp = 24
    assert len(memops) == 24, len(memops)
    assert len(ev_reads) == 1, ev_reads
    assert hole_reads == [(7, 0x304)], hole_reads
    assert len(rec_slot_writes) == 1, rec_slot_writes

    # record deref：恰好 5 个固定偏移，且全部在最后一个范围检查分支之后
    assert rec_reads == [(i, o) for i, o in zip([i for i, _ in rec_reads],
                                                [0x1C68, 0x1C6C, 0xC98, 0xCA4, 0x22B0])], rec_reads
    assert all(i > last_range_branch for i, _ in rec_reads), (rec_reads, last_range_branch)

    # 洞写白名单 + 固定偏移集合
    assert all(IDX["flush_begin"] <= o < IDX["flush_end"] for _, o in hole_writes), hole_writes
    assert sorted(set(o for _, o in hole_writes)) == [0x300, 0x304, 0x380, 0x3A0,
                                                      0x3C0, 0x3E0, 0x400, 0x420], hole_writes
    magic_str = min(i for i, o in hole_writes if o == 0x300)
    count_str = min(i for i, o in hole_writes if o == 0x304)
    rec_slot_str = rec_slot_writes[0][0]
    first_rec_read = min(i for i, _ in rec_reads)
    assert magic_str < count_str < rec_slot_str < first_rec_read, "写入顺序异常"
    # 早期 flush：magic 行 dc 在 record deref 之前（"magic 先落盘"）
    assert magic_str < count_str < dc_idx[0], (magic_str, dc_idx, count_str)
    assert dc_idx[0] < first_rec_read, "早期 dc 必须在任何 record deref 之前"
    # magic=0xB9B9 常量断言（movz w11,#0xB9B9 = 0x5297372B 在 cave+0x14）
    assert struct.unpack_from("<I", code, 0x14)[0] == 0x5297372B
    # 重放 + 尾 b
    assert struct.unpack_from("<I", code, len(code) - 8)[0] == HOOK["orig_word"], "重放字必须是原指令"
    tail = struct.unpack_from("<I", code, len(code) - 4)[0]
    assert dec_b_target(cave_va + len(code) - 4, tail) == HOOK["next_va"]
    return dict(
        insn=len(ins), code_len=len(code), adrp_pages=[hex(p) for p in pages],
        dc_civac=len(dc_idx), dsb=dsb, cond_branches=cond_branches,
        hole_writes=[(i, hex(o)) for i, o in sorted(hole_writes)],
        record_reads=[(i, hex(o)) for i, o in rec_reads],
        sp_frame=[(i, mn, o) for i, mn, o, w in sp_ops],
        event_reads=[(i, hex(o)) for i, o in ev_reads],
        first_hole_write=magic_str,
        early_dc=dc_idx[0],
        replay_off=len(code) - 8,
        tail_b=hex(dec_b_target(cave_va + len(code) - 4, tail)),
        magic_word=hex(0x5297372B),
    )


# ---------------------------------------------------------------- 洞字段表
def hole_fields():
    f = [
        dict(off=0x300, size=4, name="magic", meaning="0xB9B9 = v5.5 cave 执行过"),
        dict(off=0x304, size=4, name="count", meaning="End 站点命中次数（idx=count&7）"),
    ]
    for i in range(8):
        f.append(dict(off=0x340 + i * 8, size=8, name="record[%d]" % i,
                      meaning="x24 = record 指针（池记录 0x22B8B，Begin memcpy 目标）"))
    for i in range(8):
        f.append(dict(off=0x380 + i * 4, size=4, name="rec1C68[%d]" % i,
                      meaning="u32[record+0x1C68]（PAS 描述符首 4B；End 打包源）"))
    for i in range(8):
        f.append(dict(off=0x3A0 + i * 4, size=4, name="rec1C6C[%d]" % i,
                      meaning="u32[record+0x1C6C] 描述符门；≠0 ⇒ param+0x90=record+0x1C68"))
    for i in range(8):
        f.append(dict(off=0x3C0 + i * 4, size=4, name="recC98[%d]" % i,
                      meaning="u32[record+0xC98] pas[0]（交叉核对 v5.4 plan 侧采样）"))
    for i in range(8):
        f.append(dict(off=0x3E0 + i * 4, size=4, name="recCA4[%d]" % i,
                      meaning="u32[record+0xCA4] pas[1]（交叉核对）"))
    for i in range(8):
        f.append(dict(off=0x400 + i * 4, size=4, name="rec22B0[%d]" % i,
                      meaning="u32[record+0x22B0]（池记录 0x22B8 内尾边界附近）"))
    for i in range(8):
        f.append(dict(off=0x420 + i * 4, size=4, name="eventA6658[%d]" % i,
                      meaning="u32[VA 0x1_160B6658] 事件块；bit1=1 ⇒ J1（PAS/PD 使能事件）"))
    return f


# ---------------------------------------------------------------- staging 计划
def stage_plan(cave_len, hook_word, hook_le):
    descs = [
        dict(i=0, src="cave2", dst_pa=CAVE2_PA0, dst_va=CAVE2_VA0, file=CAVE2_FILE0,
             len=cave_len, src_off=0, new="cave_v55.bin（本文件汇编）", exp="live(cave2 区)"),
        dict(i=1, src="hook2", dst_pa=HOOK["pa"], dst_va=HOOK["va"], file=HOOK["file"],
             len=4, src_off=cave_len, new="b %#x" % CAVE2_VA0, exp="live(hook2)"),
    ]
    new_total = sum(d["len"] for d in descs)
    desc_bytes = b"".join(struct.pack("<QII", d["dst_pa"], d["len"], d["src_off"]) for d in descs)
    return dict(
        descs=descs, ndesc=len(descs), desc_bytes_hex=desc_bytes.hex(),
        new_total=new_total, exp_total=new_total, limit="0x400",
        flags=1, flags_note="代码补丁必须 MB_FLAGS=1（ic ialluis）",
        win0=[hex(0x4_10000000), hex(0x4_30000000)],
        win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x1000)],
        hook_stock=HOOK["orig_le"], hook_new=hook_le,
        cave_new_src="cave_v55.bin",
        gate_rule=dict(
            cave2="live ∈ {全零 stock, cave_v55.bin}",
            hook2="live ∈ {stock 098d83d2, 本包 b 编码}",
            exp_note="EXP = 现场 live 值（门禁校验通过后回填）；NEW = 本包字节",
            h1v3_readonly="read_v55 侧门禁只读核对：SDM10 192B(+0x8E=1) + map/TG/VdOut/T0 四段",
            e1_e2_readonly="read_v55 侧门禁只读核对：E1 ∈ {stock,NOP}；E2 ∈ {stock,mov w2,#1}",
        ),
    )


# ---------------------------------------------------------------- main
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, hex(len(img))
    assert hashlib.sha256(img).hexdigest() == APP_SHA256, "app image sha mismatch"

    # ---------- 站点 / 零区断言 ----------
    for off, le, word in HOOK_CTX:
        got = img[off:off + 4]
        assert got.hex() == le, ("image drift @%#x" % off, got.hex(), le)
        assert struct.unpack("<I", got)[0] == word
    assert img[HOOK["file"]:HOOK["file"] + 4] == bytes.fromhex(HOOK["orig_le"])
    assert img[HOOK["next_file"]:HOOK["next_file"] + 4] == struct.pack("<I", HOOK["next_word"])
    assert img[CAVE2_FILE0:CAVE2_AREA_END] == b"\0" * (CAVE2_AREA_END - CAVE2_FILE0), \
        "cave2 区 0x1E90..0x2000 不是全零"
    assert img[V54_CAVE[0]:V54_CAVE[1]] == b"\0" * (V54_CAVE[1] - V54_CAVE[0]), \
        "v5.4 cave 区 0x1DC0..0x1E84 不是全零"

    # ---------- 汇编 + 打补丁 ----------
    raw = assemble(ASM)
    assert len(raw) % 4 == 0, len(raw)
    code = patch_words(raw, CAVE2_VA0)
    cave_len = len(code)
    assert cave_len <= CAVE2_LIMIT, "cave %dB > 0x%X" % (cave_len, CAVE2_LIMIT)
    assert CAVE2_FILE0 + cave_len <= CAVE2_AREA_END, "cave 越过 0x2000"
    audit = audit_cave(code, CAVE2_VA0)

    # hook b 编码
    hook_word = enc_b(HOOK["va"], CAVE2_VA0)
    hook_le = struct.pack("<I", hook_word).hex()
    assert dec_b_target(HOOK["va"], hook_word) == CAVE2_VA0
    assert (hook_word & 0xFC000000) == 0x14000000
    assert hook_le != HOOK["orig_le"]
    assert CAVE2_VA0 - HOOK["va"] in range(-(1 << 27), 1 << 27), "b 超出 ±128MB"

    (HERE / "cave_v55.bin").write_bytes(code)

    stage = stage_plan(cave_len, hook_word, hook_le)
    assert stage["new_total"] == cave_len + 4 <= 0x400

    meta = dict(
        package="v5.5 End 侧 record 描述符探针包（2 desc：cave2 + hook2）",
        date="2026-12-10",
        offline=True,
        note="纯离线构建：不连相机、不碰 USB、不调用 lumix_test_gate；上机另走 SOP/六道门",
        image=dict(path="work/compress_pr_app.bin", sha256=APP_SHA256, size=hex(APP_SIZE)),
        app=dict(va=hex(APP_VA), pa=hex(APP_PA)),
        address_note=("file→VA = APP_VA + file；hook 站点 VA=%#x（任务行文 0x1_1D3075C 为笔误，"
                      "由 file 0xD4075C 计算应为 0x1_1D77675C），cave VA=%#x"
                      % (HOOK["va"], CAVE2_VA0)),
        hook=dict(
            name=HOOK["name"], site_file=hex(HOOK["file"]), site_va=hex(HOOK["va"]),
            site_pa=hex(HOOK["pa"]), orig_word=hex(HOOK["orig_word"]), orig_le=HOOK["orig_le"],
            new_word=hex(hook_word), new_le=hook_le, target_va=hex(CAVE2_VA0),
            next_file=hex(HOOK["next_file"]), next_va=hex(HOOK["next_va"]),
            next_word=hex(HOOK["next_word"]),
            context=[dict(file=hex(o), le=le, word=hex(w)) for o, le, w in HOOK_CTX],
            role="End 函数（file 0xD3F920）PAS 描述符判定现场：x24=record 指针",
            orig_bytes_note="原 4B 098d83d2 = mov x9,#0x1c68；替换后由 cave 末尾重放同一条",
        ),
        cave=dict(
            file0=hex(CAVE2_FILE0), va=hex(CAVE2_VA0), pa=hex(CAVE2_PA0),
            len=cave_len, code_len=cave_len, limit=hex(CAVE2_LIMIT),
            area_end=hex(CAVE2_AREA_END), v54_cave=dict(start=hex(V54_CAVE[0]), end=hex(V54_CAVE[1])),
            insns=audit.get("insn"), replay_off=audit.get("replay_off"),
            replay_word=HOOK["orig_le"], tail_b=audit.get("tail_b"),
            scratch="x10-x17（stp 保存/恢复，SP 帧 0x40）；x0-x8/x10-x17/x20-x24/x30/SP 保持；x9=0x1C68",
            nzcv=("不保存：安全——返回点 0xD4075C add / 0xD40760 ldr 不读标志，"
                  "0xD40764 cmp 重新置标志后 0xD40768 csel 才使用"),
            layout=[
                dict(stage="0", what="stp x10..x17,[sp,#-0x40]! 保存 scratch（4 条）"),
                dict(stage="1", what="0x300 magic=0xB9B9 + 0x304 count++；magic 行 dc civac + dsb ish（最先落盘）"),
                dict(stage="2", what="idx=count&7；0x340+idx*8=x24（record 指针，无条件）"),
                dict(stage="3", what="x24 ∈ [0x1_0F000000,0x1_40000000) 才 deref：0x380/0x3A0/0x3C0/0x3E0/0x400 +idx*4 = rec+0x1C68/+0x1C6C/+0xC98/+0xCA4/+0x22B0"),
                dict(stage="4", what="0x420+idx*4 = u32[VA 0x1_160B6658]（事件 A6658，无条件）"),
                dict(stage="5", what="flush 洞 0x300..0x43F（5 行 dc civac 循环）+ dsb ish"),
                dict(stage="6", what="恢复 x10-x17/SP → mov x9,#0x1c68（原指令语义）→ b %#x" % HOOK["next_va"]),
            ],
            audit=audit,
        ),
        hole=dict(
            va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
            read_off=hex(IDX["flush_begin"]), read_len=hex(IDX["flush_end"] - IDX["flush_begin"]),
            ids=dict(magic=hex(IDX["magic"]), count=hex(IDX["count"]), record_base=hex(IDX["rec"]),
                     rec1C68_base=hex(IDX["f1C68"]), rec1C6C_base=hex(IDX["f1C6C"]),
                     recC98_base=hex(IDX["fC98"]), recCA4_base=hex(IDX["fCA4"]),
                     rec22B0_base=hex(IDX["f22B0"]), event_base=hex(IDX["event"])),
            idx_formula="idx = count & 7（先 count++ 再取；首次写组 1，8 组环形，第 9 次覆盖组 1）",
            flush=[hex(IDX["flush_begin"]), hex(IDX["flush_end"])],
            fields=hole_fields(),
        ),
        event=dict(va=hex(EVENT["va"]), pa=hex(EVENT["pa"]), bit=1,
                   meaning="A6658 bit1 = J1（PAS/PD 使能事件）；0 表示未产生"),
        record=dict(
            ptr="x24（End 现场）；池记录大小 0x22B8B，来自 Begin 0xD3B080 的 memcpy 目标",
            range="[0x1_0F000000, 0x1_40000000)（cave 内范围检查，无效值不 deref）",
            begin_memcpy="Begin 只拷 plan 0xD20 ⇒ +0x1C68/+0x1C6C 在 0xD20 之外、app 无写者",
            key_evidence="rec+0x1C6C != 0 ⇔ End 的 param+0x90 非空 ⇔ PAS 描述符已被回填（跨组件假设成立）",
        ),
        stage=stage,
        judgment=dict(
            criteria=[
                "magic=0xB9B9 且 count>0 ⇒ End 站点被命中（hook 生效且 End 执行）",
                "rec1C6C 任一 ≠0 ⇒ DESC_PRESENT：record 描述符被回填，跨组件假设成立；再看 event bit1",
                "rec1C68/rec1C6C 全 0 ⇒ DESC_NULL：End 现场无 PAS 描述符（RTOS 未回填）⇒ app 侧不可达",
                "record 全 0/越界 ⇒ REC_NULL：End 现场 x24 无效（拿不到 record 指针）",
                "eventA6658 bit1=1 ⇒ EVENT_ON：J1（PAS/PD 使能事件）已产生",
                "recC98/recCA4（record 侧 pas）与 v5.4 plan 侧 plan+0xC98/CA4 交叉核对",
            ],
            expected_if_backfilled="DESC_PRESENT（rec1C6C≠0）+ 可能 EVENT_ON",
            expected_if_not="DESC_NULL（rec1C68/rec1C6C 全 0）⇒ 判定为固件级边界（跨组件不回填）",
        ),
        unicorn_expected=dict(
            note="见 unicorn_test.py：>=25 断言（字段落洞/无效 record 不 deref/寄存器保持/x9/PC/count/槽轮转）",
        ),
    )
    (HERE / "build_v55.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    print("cave : %dB (=%d insns)  file 0x%X..0x%X  VA %#x  PA %#x  (limit 0x%X)"
          % (cave_len, cave_len // 4, CAVE2_FILE0, CAVE2_FILE0 + cave_len,
             CAVE2_VA0, CAVE2_PA0, CAVE2_LIMIT))
    print("  末尾: replay@+0x%X = %s ; tail b -> %s"
          % (audit["replay_off"], HOOK["orig_le"], audit["tail_b"]))
    print("  audit:", json.dumps({k: audit[k] for k in
                                 ("insn", "adrp_pages", "record_reads", "dc_civac", "dsb",
                                  "cond_branches", "first_hole_write")}))
    print("hook : file %#x: %s (mov x9,#0x1c68) -> word %#010x (le %s) => %#x"
          % (HOOK["file"], HOOK["orig_le"], hook_word, hook_le, CAVE2_VA0))
    print("next : file %#x  VA %#x  word %#010x (%s)"
          % (HOOK["next_file"], HOOK["next_va"], HOOK["next_word"],
             "add x0,x24,x9",))
    print("stage: NDESC=%d NEW=%dB (cave %d + hook 4) <= 0x400 ; FLAGS=1"
          % (stage["ndesc"], stage["new_total"], cave_len))
    for d in stage["descs"]:
        print("  [%d] %-6s dst PA %#011x len %4d src_off %3d"
              % (d["i"], d["src"], d["dst_pa"], d["len"], d["src_off"]))
    print("written: cave_v55.bin, build_v55.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

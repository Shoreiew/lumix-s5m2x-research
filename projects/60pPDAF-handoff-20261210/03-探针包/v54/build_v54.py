#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v54.py -- v5.4「录制中真相探针包」构建（纯离线，不连相机/不碰 USB/不跑 gate）

目标（一次 EL3 staging 完成 5 个描述符）：
  1) SDM10 完整 h1v3 192B（含 +0x8E=0x01 PAS 门开关）→ PA 0x4_1EAF9F60
  2) E1 代码补丁（file 0x89F834: 60260034 -> 1f2003d5 NOP）→ PA 0x4_1D2D5834
  3) cave（本文件汇编；放 file 0x1DC0，长度 <= 0x110；PA 0x4_1CA37DC0）
  4) hook（file 0x8CB110 Begin thunk 入口原字 a9be53f3 -> b cave）→ PA 0x4_1D301110
  5) 清洞（PA 0x4_1A000100，覆盖 cave 全部写入面 0x100..0x260）

cave 语义（hook 0x8CB110 入口，x1=plan、x2=outblock、x0=lock id、x30=调用者 LR）：
  · 先写 magic=0xB8B8 + count++，立刻 dc civac + dsb ish（任何 fault 前痕迹落盘）；
  · idx = count & 7；0x140+idx*8 = x30(LR)；0x180+idx*8 = x1(plan)；
  · 仅当 (x1>>28)==0x11（plan ∈ [0x1_10000000,0x1_20000000)）才 deref：
      0x1C0+idx*4 = u8[plan+0xC98]（pas[0]）
      0x1E0+idx*4 = u8[plan+0xCA4]（pas[1]）
      0x200+idx*4 = u8[plan+0x10] （cmd 槽；537 §537 D4 的路径身份辅助）
      0x220+idx*4 = u32[plan+0x0] （可选低风险采样）
  · 0x240+idx*4 = u32[VA 0x1_160B6658]（事件块 A6658，J1 bit1）
  · 每轮 flush 洞 0x100..0x260（6 行 dc civac + dsb ish）；
  · 恢复 NZCV（SP 帧 0x10，重放前 SP 回入口值）→ .word 0xa9be53f3（重放 stock
    stp x19,x20,[sp,#-0x20]!）→ b 0x1_1D301114（尾 b，不破坏 x30）。
  · 不破坏 x0/x1/x2/x19/x20/x30；scratch 只用 x9-x17；不碰 SP 语义（重放前已恢复入口 SP）。

产物：cave_v54.bin / build_v54.json
运行：.venv-mac/bin/python work/s9port/probe/v54/build_v54.py
"""
import hashlib
import json
import struct
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]                       # <repo>
APP = ROOT / "work" / "compress_pr_app.bin"
M7 = ROOT / "work" / "mode7"

# ---------------- 地址常量（◆ 静态结论） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILE0 = 0x1DC0
CAVE_VA0 = APP_VA + CAVE_FILE0               # 0x1_1CA37DC0
CAVE_PA0 = APP_PA + CAVE_FILE0               # 0x4_1CA37DC0
CAVE_LIMIT = 0x110                           # 0x1DC0+0x110=0x1ED0 < v5.2 cave B 0x1EDC
CAVE_AREA_END = 0x1EDC                       # v5.2 cave B 起点；本包不得越界

HOOK = dict(
    name="begin_thunk", file=0x8CB110,
    va=APP_VA + 0x8CB110, pa=APP_PA + 0x8CB110,
    orig_word=0xA9BE53F3, orig_le="f353bea9",   # stp x19,x20,[sp,#-0x20]!
    next_file=0x8CB114, next_va=APP_VA + 0x8CB114,
    next_word=0xAA0103F3,                      # mov x19,x1（入 thunk 后 x1=plan 被搬进 x19）
)
E1 = dict(
    file=0x89F834, va=APP_VA + 0x89F834, pa=APP_PA + 0x89F834,
    stock_le="60260034", stock_word=0x34002660,
    new_le="1f2003d5", new_word=0xD503201F,     # NOP
)
SDM10 = dict(
    file=0x20C3F60, va=APP_VA + 0x20C3F60, pa=APP_PA + 0x20C3F60, len=192,
    payload_off=0, expect_off=0,
    pas_gate_off=0x8E, pas_gate_stock=0x00, pas_gate_new=0x01,
)
# 前轮已写入的四段（h1v3 其余部分）；file/PA/len/payload_off
H1V3_FOUR = [
    dict(name="map[10]", file=0x20BADD2, len=1, payload_off=192),
    dict(name="TG(10,5994)", file=0x20BDB4C, len=4, payload_off=193),
    dict(name="VdOut[10]", file=0x20BB438, len=44, payload_off=197),
    dict(name="T0[46]", file=0x209E8C8, len=4, payload_off=241),
]
for _s in H1V3_FOUR:
    _s["va"] = APP_VA + _s["file"]
    _s["pa"] = APP_PA + _s["file"]

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
CLEAR_OFF = 0x100
CLEAR_LEN = 0x160            # 0x100..0x260：覆盖 cave 全部写入面（> 任务行文 256B；仍在 NEW<=0x400 内）
CLEAR_SPEC_LEN = 0x100       # 任务行文写的 256B（read_v54/stage 支持 --clear-len 覆盖）

EVENT = dict(va=0x1_160B6658, pa=0x4_160B6658)          # 只读采样，不 staging
EVENT_PAGE = EVENT["va"] & ~0xFFF                       # 0x1_160B6000

# ---------------- cave 汇编 ----------------
# 指令预算：49 条 = 196B <= 0x110。
# 占位符：0xDEAD00.. = adrp（tag 0=洞，tag 1=事件页）；0xBEEF00.. = b NEXT
ASM = r"""
.text
.global _start
_start:
    /* prologue：NZCV 存 SP 帧（0x10）；x9-x17 为 scratch；x0/x1/x2/x19/x20/x30 不动 */
    sub     sp, sp, #0x10
    mrs     x17, nzcv
    str     x17, [sp]
    .word   0xDEAD0009                  /* adrp x9, 洞页 0x1_1A000000 */
    /* ---- 1) 最先落盘：magic + count，并立刻 dc civac + dsb ish ---- */
    movz    w10, #0xB8B8
    str     w10, [x9, #0x100]
    ldr     w10, [x9, #0x104]
    add     w10, w10, #1
    str     w10, [x9, #0x104]
    and     w13, w10, #7
    add     x17, x9, #0x100
    dc      civac, x17
    dsb     ish
    /* ---- 2) idx 槽地址 + LR/plan 无条件采样 ---- */
    add     x14, x9, x13, lsl #3
    add     x15, x9, x13, lsl #2
    str     x30, [x14, #0x140]
    str     x1,  [x14, #0x180]
    /* ---- 3) plan 范围检查：(x1>>28)==0x11 才 deref ---- */
    lsr     x16, x1, #28
    cmp     x16, #0x11
    b.ne    1f
    ldrb    w16, [x1, #0xC98]
    str     w16, [x15, #0x1C0]
    ldrb    w16, [x1, #0xCA4]
    str     w16, [x15, #0x1E0]
    ldrb    w16, [x1, #0x10]
    str     w16, [x15, #0x200]
    ldr     w16, [x1]
    str     w16, [x15, #0x220]
1:
    /* ---- 4) 事件块 A6658（固定只读面，范围检查之后）---- */
    .word   0xDEAD010B                  /* adrp x11, 事件页 0x1_160B6000 */
    ldr     w16, [x11, #0x658]
    str     w16, [x15, #0x240]
    /* ---- 5) flush 洞 0x100..0x260（6 行）+ dsb ish ---- */
    add     x16, x9, #0x100
    dc      civac, x16
    add     x16, x9, #0x140
    dc      civac, x16
    add     x16, x9, #0x180
    dc      civac, x16
    add     x16, x9, #0x1C0
    dc      civac, x16
    add     x16, x9, #0x200
    dc      civac, x16
    add     x16, x9, #0x240
    dc      civac, x16
    dsb     ish
    /* ---- 6) 恢复 NZCV / SP（回入口值）→ 重放 stock 指令 → 尾 b 回 0x8CB114 ---- */
    ldr     x17, [sp]
    msr     nzcv, x17
    add     sp, sp, #0x10
    .word   0xA9BE53F3                  /* 重放 stock：stp x19,x20,[sp,#-0x20]! */
    .word   0xBEEF0000                  /* b 0x1_1D301114（尾 b，x30 不动） */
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
    """capstone 逐指令审计：adrp 页 / 解引用顺序 / 写白名单 / 重放+尾 b。"""
    try:
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM, CS_AC_WRITE
        from capstone.arm64_const import ARM64_OP_MEM, ARM64_OP_REG, ARM64_OP_IMM
    except ImportError:
        return dict(skipped="capstone missing")
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    ins = list(md.disasm(code, cave_va))
    assert len(ins) * 4 == len(code), (len(ins), len(code))

    adrp = {}
    pages = []
    memops = []          # (index, mnem, base_reg_name, off, is_write, size)
    branch_idx = None
    mrs_nzcv = msr_nzcv = 0
    dc = dsb = 0
    for i, x in enumerate(ins):
        mn = x.mnemonic
        if mn == "adrp":
            rd = x.operands[0].reg
            page = x.operands[1].imm
            adrp[i] = (rd, page)
            pages.append(page)
        elif mn == "dc":
            dc += 1
        elif mn == "dsb":
            dsb += 1
        elif mn == "mrs" and "nzcv" in x.op_str:
            mrs_nzcv += 1
        elif mn == "msr" and "nzcv" in x.op_str:
            msr_nzcv += 1
        if mn.startswith("b.") and branch_idx is None:
            branch_idx = i
        for op in x.operands:
            if op.type == ARM64_OP_MEM:
                memops.append((i, mn, x.reg_name(op.mem.base), op.mem.disp,
                               bool(mn.startswith("st")), getattr(op, "size", 0)))
    assert len(pages) == 2 and sorted(pages) == sorted(ADRP_TARGETS.values()), pages
    assert mrs_nzcv == 1 and msr_nzcv == 1, (mrs_nzcv, msr_nzcv)
    assert dc == 7 and dsb == 2, (dc, dsb)          # 1 早 flush + 6 行终 flush；2 个 dsb
    assert branch_idx is not None, "no conditional branch"

    hole_pages = set(ADRP_TARGETS.values())
    writes, reads = [], []
    for i, mn, base, off, isw, size in memops:
        # 解析 base 的实际页（adrp 结果或派生寄存器）
        if base == "x9":
            page = pages[0]
        elif base in ("x14", "x15"):
            page = pages[0]                        # 由 add x14/x15, x9, x13, lsl ...
        elif base == "x11":
            page = pages[1]
        elif base == "x1":
            page = None                            # plan（运行期指针）
        elif base == "sp":
            page = "sp"
        else:
            raise AssertionError("unexpected base %s at %s" % (base, mn))
        rec = dict(idx=i, mnem=mn, base=base, page=page, off=off, is_write=isw, size=size)
        (writes if isw else reads).append(rec)

    # 写白名单：只允许 洞 0x100..0x260 + [sp] 的 NZCV 帧
    for w in writes:
        if w["page"] == "sp":
            if w["off"] == -0x20 and w["idx"] == len(ins) - 2:
                continue                       # 末尾重放的 stock stp x19,x20,[sp,#-0x20]!
            assert w["off"] == 0, w            # NZCV 帧 [sp]
            continue
        assert w["page"] == HOLE["va"], w
        assert 0x100 <= w["off"] < 0x260, w
    # 读白名单：洞 0x100..0x260 / 事件页 +0x658 / plan 4 个偏移 / [sp]
    plan_reads = []
    for r in reads:
        if r["page"] == "sp":
            assert r["off"] == 0
        elif r["page"] == HOLE["va"]:
            assert 0x100 <= r["off"] < 0x260, r
        elif r["page"] == EVENT_PAGE:
            assert r["off"] == 0x658, r
        elif r["base"] == "x1":
            plan_reads.append(r)
        else:
            raise AssertionError(r)
    assert sorted(r["off"] for r in plan_reads) == [0, 0x10, 0xC98, 0xCA4], plan_reads
    assert all(r["idx"] > branch_idx for r in plan_reads), "plan deref before range check"
    # 关键寄存器的写：x30 / x1 落洞；洞 magic/count 在最早
    key_w = {(w["base"], w["off"]) for w in writes}
    assert ("x14", 0x140) in key_w and ("x14", 0x180) in key_w, key_w
    # 重放 + 尾 b
    assert struct.unpack_from("<I", code, len(code) - 8)[0] == HOOK["orig_word"]
    assert dec_b_target(cave_va + len(code) - 4,
                        struct.unpack_from("<I", code, len(code) - 4)[0]) == HOOK["next_va"]
    # 条件分支落在 cave 内
    bne = ins[branch_idx]
    assert 0 < bne.operands[0].imm - (cave_va + 4 * branch_idx) <= len(code)
    return dict(
        insn=len(ins), code_len=len(code), adrp_pages=[hex(p) for p in pages],
        adrp_regs={ins[i].reg_name(adrp[i][0]): hex(adrp[i][1]) for i in adrp},
        writes=[(w["idx"], w["base"], hex(w["off"]), w["size"]) for w in writes],
        reads=[(r["idx"], r["base"], hex(r["off"]), r["size"]) for r in reads],
        plan_reads=[(r["idx"], hex(r["off"])) for r in plan_reads],
        branch_insn=branch_idx, branch_mnem=bne.mnemonic,
        dc_civac=dc, dsb=dsb, mrs_nzcv=mrs_nzcv, msr_nzcv=msr_nzcv,
        replay_off=len(code) - 8,
        tail_b=hex(dec_b_target(cave_va + len(code) - 4,
                                struct.unpack_from("<I", code, len(code) - 4)[0])),
    )


# ---------------------------------------------------------------- 洞字段表
def hole_fields():
    f = [
        dict(off=0x100, size=4, name="magic", meaning="0xB8B8 = v5.4 cave 执行过"),
        dict(off=0x104, size=4, name="count", meaning="Begin thunk 命中次数（idx=count&7）"),
        dict(off=0x108, size=4, name="reserved", meaning="保留（0）"),
    ]
    for i in range(8):
        f.append(dict(off=0x140 + i * 8, size=8, name="lr[%d]" % i,
                      meaning="x30=Begin thunk 调用者 LR（视频路径 0x89C55C）"))
    for i in range(8):
        f.append(dict(off=0x180 + i * 8, size=8, name="plan[%d]" % i,
                      meaning="x1=plan 指针"))
    for i in range(8):
        f.append(dict(off=0x1C0 + i * 4, size=4, name="planC98[%d]" % i,
                      meaning="u8[plan+0xC98] pas[0].output_enable（期望 1）"))
    for i in range(8):
        f.append(dict(off=0x1E0 + i * 4, size=4, name="planCA4[%d]" % i,
                      meaning="u8[plan+0xCA4] pas[1].output_enable"))
    for i in range(8):
        f.append(dict(off=0x200 + i * 4, size=4, name="planP10[%d]" % i,
                      meaning="u8[plan+0x10]（cmd 槽；1/2 路径身份辅助）"))
    for i in range(8):
        f.append(dict(off=0x220 + i * 4, size=4, name="planP0[%d]" % i,
                      meaning="u32[plan+0x0]（可选低风险采样）"))
    for i in range(8):
        f.append(dict(off=0x240 + i * 4, size=4, name="eventA6658[%d]" % i,
                      meaning="u32[PA 0x4_160B6658] 事件块 J1；bit1=1 表示 PAS 使能事件"))
    return f


# ---------------------------------------------------------------- main
def main():
    img = APP.read_bytes()
    pay = (M7 / "m7_payload.bin").read_bytes()
    exp = (M7 / "m7_expect.bin").read_bytes()
    desc7 = (M7 / "m7_desc.bin").read_bytes()

    # ---------- 镜像/站点断言 ----------
    assert len(img) == APP_SIZE, hex(len(img))
    assert hashlib.sha256(img).hexdigest() == APP_SHA256, "app image sha mismatch"
    assert len(pay) == 245 and len(exp) == 245 and len(desc7) == 80
    assert img[HOOK["file"]:HOOK["file"] + 4] == bytes.fromhex(HOOK["orig_le"])
    assert img[HOOK["next_file"]:HOOK["next_file"] + 4] == struct.pack("<I", HOOK["next_word"])
    assert img[E1["file"]:E1["file"] + 4] == bytes.fromhex(E1["stock_le"])
    assert img[CAVE_FILE0:CAVE_AREA_END] == b"\0" * (CAVE_AREA_END - CAVE_FILE0), \
        "cave 区 0x1DC0..0x1EDC 不是全零"
    sdm_stock = img[SDM10["file"]:SDM10["file"] + SDM10["len"]]
    assert sdm_stock == exp[SDM10["expect_off"]:SDM10["expect_off"] + 192], \
        "静态 SDM10 != m7_expect[0:192]"
    assert pay[0x8E] == SDM10["pas_gate_new"] and exp[0x8E] == SDM10["pas_gate_stock"], \
        ("payload[0x8E]", pay[0x8E], "expect[0x8E]", exp[0x8E])
    assert pay[0:192] != exp[0:192]
    for s in H1V3_FOUR:
        assert img[s["file"]:s["file"] + s["len"]] == \
            exp[s["payload_off"]:s["payload_off"] + s["len"]], s["name"]

    # ---------- 汇编 + 打补丁 ----------
    raw = assemble(ASM)
    assert len(raw) % 4 == 0, len(raw)
    code = patch_words(raw, CAVE_VA0)
    cave_len = len(code)
    assert cave_len <= CAVE_LIMIT, "cave %dB > 0x%X" % (cave_len, CAVE_LIMIT)
    assert CAVE_FILE0 + cave_len <= CAVE_AREA_END, "cave 越过 v5.2 cave B 区 0x1EDC"
    audit = audit_cave(code, CAVE_VA0)

    # hook b 编码
    hook_word = enc_b(HOOK["va"], CAVE_VA0)
    hook_le = struct.pack("<I", hook_word).hex()
    assert dec_b_target(HOOK["va"], hook_word) == CAVE_VA0
    assert (hook_word & 0xFC000000) == 0x14000000
    assert hook_le != HOOK["orig_le"]

    (HERE / "cave_v54.bin").write_bytes(code)

    # ---------- staging 计划（5 desc） ----------
    cave_live_src = "live(cave 区) / 全零"
    descs = [
        dict(i=0, src="sdm10_192", dst_pa=SDM10["pa"], dst_va=SDM10["va"], file=SDM10["file"],
             len=192, src_off=SDM10["payload_off"],
             new="m7_payload.bin[0:192]（完整 h1v3，含 +0x8E=1）", exp="live(SDM10 192B)"),
        dict(i=1, src="e1_nop", dst_pa=E1["pa"], dst_va=E1["va"], file=E1["file"], len=4,
             src_off=192, new="1f2003d5（NOP，使 eep 站执行 ctx+0x3C..3F=1；已是 NOP 则 no-op）",
             exp="live(E1)"),
        dict(i=2, src="cave", dst_pa=CAVE_PA0, dst_va=CAVE_VA0, file=CAVE_FILE0,
             len=cave_len, src_off=196, new="cave_v54.bin", exp=cave_live_src),
        dict(i=3, src="hook", dst_pa=HOOK["pa"], dst_va=HOOK["va"], file=HOOK["file"], len=4,
             src_off=196 + cave_len, new="b 0x1_1CA37DC0", exp="live(hook；stock 或已装)"),
        dict(i=4, src="hole_clear", dst_pa=HOLE["pa"] + CLEAR_OFF,
             dst_va=HOLE["va"] + CLEAR_OFF, file=None, len=CLEAR_LEN,
             src_off=200 + cave_len,
             new="全零 0x%X..0x%X（覆盖 cave 全部写入面）" % (CLEAR_OFF, CLEAR_OFF + CLEAR_LEN),
             exp="live(hole)"),
    ]
    new_total = sum(d["len"] for d in descs)
    assert new_total == 192 + 4 + cave_len + 4 + CLEAR_LEN
    assert new_total <= 0x400, "NEW %dB > 0x400" % new_total
    exp_total = new_total
    desc_bytes = b"".join(struct.pack("<QII", d["dst_pa"], d["len"], d["src_off"]) for d in descs)
    assert len(desc_bytes) == 80

    meta = dict(
        package="v5.4 录制中真相探针包（一次 EL3 staging：SDM10 h1v3 全量 + E1 + cave + hook + 清洞）",
        date="2026-12-10",
        offline=True,
        note="纯离线构建：不连相机、不碰 USB、不调用 lumix_test_gate；上机另走 SOP/六道门",
        image=dict(path="work/compress_pr_app.bin", sha256=APP_SHA256, size=hex(APP_SIZE)),
        app=dict(va=hex(APP_VA), pa=hex(APP_PA)),
        hook=dict(
            name=HOOK["name"], site_file=hex(HOOK["file"]), site_va=hex(HOOK["va"]),
            site_pa=hex(HOOK["pa"]), orig_word=hex(HOOK["orig_word"]),
            orig_le=HOOK["orig_le"], new_word=hex(hook_word), new_le=hook_le,
            target_va=hex(CAVE_VA0), next_file=hex(HOOK["next_file"]),
            next_va=hex(HOOK["next_va"]), next_word=hex(HOOK["next_word"]),
            role="Begin thunk 入口：x0=lock id、x1=plan、x2=outblock、x30=调用者 LR",
        ),
        e1=dict(file=hex(E1["file"]), va=hex(E1["va"]), pa=hex(E1["pa"]),
                stock_le=E1["stock_le"], new_le=E1["new_le"],
                role="NOP 掉 cbz；使 eep 站执行 ⇒ ctx+0x3C..3F=!eep+0x188D8.bit13=1"),
        sdm10=dict(file=hex(SDM10["file"]), va=hex(SDM10["va"]), pa=hex(SDM10["pa"]),
                   len=192, payload="work/mode7/m7_payload.bin[0:192]",
                   expect="work/mode7/m7_expect.bin[0:192]（stock，构建断言静态镜像==expect）",
                   payload_sha256=hashlib.sha256(pay[0:192]).hexdigest(),
                   expect_sha256=hashlib.sha256(exp[0:192]).hexdigest(),
                   pas_gate=dict(off="0x8e", stock=0, new=1,
                                 role="PAS 门开关：G2 sanitize 前 desc[+0x8E]==0 ⇒ 清 ctx+0x3C..，pas 必 0")),
        h1v3_four=[dict(name=s["name"], file=hex(s["file"]), va=hex(s["va"]), pa=hex(s["pa"]),
                        len=s["len"], payload_off=s["payload_off"]) for s in H1V3_FOUR],
        cave=dict(
            file0=hex(CAVE_FILE0), va=hex(CAVE_VA0), pa=hex(CAVE_PA0),
            len=cave_len, code_len=cave_len, limit=hex(CAVE_LIMIT),
            next_cave_b_area=hex(CAVE_AREA_END),
            insns=audit.get("insn"), replay_off=audit.get("replay_off"),
            replay_word=HOOK["orig_le"], tail_b=audit.get("tail_b"),
            scratch="x9-x17（caller-saved）；x0/x1/x2/x19/x20/x30/NZCV 保持；SP 帧 0x10 仅存 NZCV 且重放前恢复",
            layout=[
                dict(stage="0", what="magic 0xB8B8 + count++ + dc civac + dsb ish（最先落盘）"),
                dict(stage="1", what="idx=count&7；0x140+idx*8=LR(x30)；0x180+idx*8=x1(plan)"),
                dict(stage="2", what="(x1>>28)==0x11 才读 plan+0xC98/0xCA4/+0x10/+0（否则跳过）"),
                dict(stage="3", what="0x240+idx*4 = u32[0x1_160B6658] 事件 A6658"),
                dict(stage="4", what="flush 洞 0x100/0x140/0x180/0x1C0/0x200/0x240 六行 + dsb ish"),
                dict(stage="5", what="恢复 NZCV/SP → 重放 a9be53f3 → b 0x1_1D301114"),
            ],
            audit=audit,
        ),
        hole=dict(
            va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
            read_off="0x100", read_len="0x160",
            ids=dict(magic=0x100, count=0x104, lr_base=0x140, plan_base=0x180,
                     planC98_base=0x1C0, planCA4_base=0x1E0, planP10_base=0x200,
                     planP0_base=0x220, event_base=0x240),
            idx_formula="idx = count & 7；8 组环形槽（第 9 次覆盖第 1 组）",
            fields=hole_fields(),
        ),
        event=dict(va=hex(EVENT["va"]), pa=hex(EVENT["pa"]), bit=1,
                   meaning="A6658 bit1 = J1（PAS/PD 使能事件）；0x00040000 表示 bit1=0"),
        stage=dict(
            descs=descs, ndesc=len(descs), desc_bytes_hex=desc_bytes.hex(),
            new_total=new_total, exp_total=exp_total, limit="0x400",
            flags=1, flags_note="代码补丁必须 MB_FLAGS=1（ic ialluis）",
            win0=[hex(0x4_10000000), hex(0x4_30000000)],
            win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x1000)],
            clear=dict(off=hex(CLEAR_OFF), len=hex(CLEAR_LEN), spec_len=hex(CLEAR_SPEC_LEN)),
            cave_new_src="cave_v54.bin",
            e1_new_le=E1["new_le"],
            hook_new_le=hook_le,
            sdm10_new_src="m7_payload.bin[0:192]",
            gate_rule=dict(
                sdm10="任意（EXP=live 记录）",
                four="map/TG/VdOut/T0 live 必须 == payload 对应段，否则 abort（先补 h1v3 四段）",
                e1="live ∈ {60260034 stock, 1f2003d5 NOP}",
                hook="live ∈ {f353bea9 stock, 本包 b 编码}",
                cave="live ∈ {全零, cave_v54.bin}",
            ),
        ),
        judgment=dict(
            lr_video_path="0x89C55C（capture_seq_monitor 0x89C0E0 内 0x89C558 的 BL 返回地址）",
            lr_path_map={
                "0x89C55C": "capture_seq_monitor（视频路径；构建者 0x89C524 所在函数）",
                "0x8AC3F0": "prores_raw",
                "0x8ACC7C": "raw_dev #1", "0x8AD080": "raw_dev #2",
                "0x8AF190": "AF", "0x8B3F80": "still_cap",
                "0x8B63A4": "still_proc", "0x8B7010": "still_readback",
            },
            criteria=[
                "count>0 且 magic=0xB8B8 ⇒ hook 在录制中命中 Begin thunk",
                "任一组 lr≈0x89C55C（±0x40）⇒ 60p 走视频提交路径（capture_seq_monitor）",
                "任一组 planC98==1 ⇒ 构建者已把 pas[0] 写 1（门②③通）",
                "任一组 planC98==0 且 LR=视频路径 ⇒ 门①②未通（SDM10+0x8E/E1 无效/未走到）",
                "任一组 eventA6658 bit1=1 ⇒ J1（PAS 使能事件）置位（链④通）",
            ],
            note="事件/字段为录制中采样，不受录制结束清零影响（537 D1 修正）",
        ),
        unicorn_expected=dict(
            commit="dev", note="见 unicorn_test.py：>=30 断言，含寄存器保持/无效 plan 不 deref/重放 PC",
        ),
    )
    (HERE / "build_v54.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    print("cave: %dB (=%d insns)  file 0x%X..0x%X  VA %#x  PA %#x"
          % (cave_len, cave_len // 4, CAVE_FILE0, CAVE_FILE0 + cave_len, CAVE_VA0, CAVE_PA0))
    print("  末尾: replay@+0x%X = %s ; tail b -> %s"
          % (audit["replay_off"], HOOK["orig_le"], audit["tail_b"]))
    print("  audit:", json.dumps({k: audit[k] for k in
                                 ("insn", "adrp_pages", "plan_reads", "dc_civac", "dsb")}))
    print("hook: file %#x: %s -> word %#010x (le %s) => %#x"
          % (HOOK["file"], HOOK["orig_le"], hook_word, hook_le, CAVE_VA0))
    print("E1  : %s -> %s ; SDM10 +0x8E: %d -> %d"
          % (E1["stock_le"], E1["new_le"], exp[0x8E], pay[0x8E]))
    print("NEW : %dB (=192+4+%d+4+%d) <= 0x400 ; NDESC=%d"
          % (new_total, cave_len, CLEAR_LEN, len(descs)))
    for d in descs:
        print("  [%d] %-10s dst PA %#011x len %4d src_off %3d"
              % (d["i"], d["src"], d["dst_pa"], d["len"], d["src_off"]))
    print("written: cave_v54.bin, build_v54.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

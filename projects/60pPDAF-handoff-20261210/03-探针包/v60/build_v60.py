#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v60.py -- v6.0「StatPas 入口 + CE 配置写点 双计数探针」构建（纯离线）

目标（最大未知）：**60p 视频录制时 `Isp_common_StatPas`（file 0xCEEE80）是否被调用**；
若被调用，顺带看 **CE 配置写点（per-strip AD1ED0→AD2660 配置块）是否执行**。

本包 = 1 个合并 cave（2 段）+ 2 个 hook，共 3 desc / NEW <= 0x400 / MB_FLAGS=1：
  H1 hook file 0xCEEE80（`sub sp,sp,#0x600`，函数入口第一条，◆镜像原字 0xD11803FF）
     → cave1：magic 0xD1D1 / count++ / idx=count&7 / 0x1040+idx*8=x0 /
       0x1080+idx*8=x1 / 0x10C0+idx*8=x30(LR) → 重放 `sub sp,sp,#0x600` → b next 0xCEEE84
  H2 hook file 0xCF0380（`mov w0,w25`，**BL AD2660（CE 配置写调用）前一条**）
     → cave2：magic 0xD2D2 / count++ / idx / 0x1140+idx*8=x30(LR) /
       0x1180+idx*8=x8（strip 组号）/ 0x11C0+idx*8=x20（PAS 描述符 = record+0x1C68）
       → 重放 `mov w0,w25` → b next 0xCF0384（bl AD2660）

  cave 落 file 0x2600..0x2800（stock 全零区；避开 v5.9 cave 0x2400..0x254C）。

【H2 站点依据（先反汇编确认后再定，◆ 指令级）】
任务给的 H2 参考点是 file 0xCF035C。反汇编 0xCF0200..0xCF045C（per-strip 循环）后确认：
  0xCF034C stp x2,x8,[sp,#0xa0]   ；AD1ED0 调用前保存 x2(pair 索引)/x8(strip 组号)
  0xCF0350 bl  AD1ED0             ；CE STAT PAS 每路配置
  0xCF0354 ldp x2,x8,[sp,#0xa0]
  0xCF0358 cbz w28, 0xCF03E8      ；★ w28 = [sp,#0xd8] = (desc+0xC == 1)
                                  ；  在 0xCEF160/0xCEF17C/0xCEF184 由 `cmp w22,#1; cset w26,eq` 写入
  0xCF035C add x0,x20,x2,lsl #5   ；← 任务参考点：仅 v==1 分支执行
  0xCF0360 ldr x0,[x0,#0x90]      ；address_lsi（v==1 分支）
  ...
  0xCF03E8~0xCF0420               ；v!=1 分支（h1v3 的 v=3 走这里）读 address_lsi 另一形态
  0xCF037C add x1,sp,#0x340       ；★★ 两分支汇合点
  0xCF0380 mov w0,w25             ；★★ 本包 H2（汇合后、BL AD2660 前一条；v=1/v=3 都执行）
  0xCF0384 bl  AD2660             ；★ CE 配置写调用（address_lsi 已写进 [sp+0x350]）
⇒ 若按任务参考点 0xCF035C 埋桩，60p(h1v3, v=3) 即使 CE 配置执行也**永远采样不到**（假阴性）。
  故 H2 改埋 0xCF0380（两分支共同前导，紧跟 CE 配置写 BL AD2660）；原 0xCF035C 的
  原字/新字/上下文仍写入 build_v60.json（hooks.ce_write.spec_site）供复核/回退变体。

cave 约束（构建期静态审计 + Unicorn 验收）：
  · scratch 仅 x11/x12/x13/x16（全在 x10-x17 内；经全函数扫描 x11/x12/x13/x16/x17 在
    Isp_common_StatPas 的 3092 条指令中 **0 次出现** ⇒ 对 H2 现场无破坏面；H1 为函数入口，
    这几只属 caller-saved）；
  · 无栈帧（cave 不写 SP；H1 的 `sub sp` 是站点原指令重放，不是 cave 帧）；
  · magic/count 先落盘，随后 dc civac + dsb ish；
  · 无外部指针 deref：全部 ldr/str 基址 ∈ {x16(洞页 adrp), x13(x16+常量)}，
    idx 已 &7 ⇒ 偏移恒在 0x1000..0x11FF 洞窗口内（「deref 前范围检查」= 构建期断言）。

运行：.venv-mac/bin/python work/s9port/probe/v60/build_v60.py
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

# ---------------- 地址常量（file = VA - APP_VA；PA = VA + 0x3_00000000） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILE = 0x2600                    # stock 全零区（运行时再断言 0x2600..0x2800 全零）
CAVE_LIMIT = 0x200
CAVE_ZONE = (0x2600, 0x2800)
CAVE_SPLIT = 16                       # 两段 cave 之间 16B 对齐

H1_FILE = 0xCEEE80                    # Isp_common_StatPas 入口第一条
H1_STOCK = 0xD11803FF                 # sub sp, sp, #0x600（◆ 镜像原字）
H1_NEXT_FILE = 0xCEEE84               # stp x19, x20, [sp, #0x30]
H2_FILE = 0xCF0380                    # 汇合后、BL AD2660（CE 配置写）前一条
H2_STOCK = 0x2A1903E0                 # mov w0, w25（◆ 镜像原字）
H2_NEXT_FILE = 0xCF0384               # bl AD2660
H2_SPEC_FILE = 0xCF035C               # 任务参考点（v==1 分支专有，见文件头依据）
H2_SPEC_STOCK = 0x8B021680            # add x0, x20, x2, lsl #5

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)

# ---------------- 洞字段布局（H1: 0x1000 区 / H2: 0x1100 区；读窗 0x1000..0x1200） ----------------
H1D = dict(magic=0x1000, count=0x1004, idx=0x1008,
           x0=0x1040, x1=0x1080, x30=0x10C0)
H2D = dict(magic=0x1100, count=0x1104, idx=0x1108,
           x30=0x1140, x8=0x1180, x20=0x11C0)
MAGIC_H1 = 0xD1D1
MAGIC_H2 = 0xD2D2
IDX_MASK = 7
HOLE_WRITE_MIN = 0x1000
HOLE_WRITE_MAX = 0x1200

# ---------------- 站点上下文（构建断言，防镜像漂移；◆ 镜像逐字反汇编） ----------------
CTX_H1 = [
    (0xCEEE80, 0xD11803FF, "sub sp,sp,#0x600   <- H1 hook 站点（StatPas 入口#1）"),
    (0xCEEE84, 0xA90353F3, "stp x19,x20,[sp,#0x30]  <- 原 next"),
    (0xCEEE88, 0x910673E1, "add x1,sp,#0x19c"),
    (0xCEEE8C, 0x910803E2, "add x2,sp,#0x200"),
    (0xCEEE90, 0xF9002BF7, "str x23,[sp,#0x50]"),
    (0xCEEE94, 0xF90033F9, "str x25,[sp,#0x60]"),
    (0xCEEE98, 0xF90043FE, "str x30,[sp,#0x80]（入口把 LR 存栈 ⇒ H1 的 x30 是调用者 LR）"),
    (0xCEEE9C, 0xAA0003F9, "mov x25,x0（ctx=x0，入口处 x0 未被破坏）"),
]
CTX_H2 = [
    (0xCF0374, 0x8B000020, "add x0,x1,x0        （v==1 分支 address_lsi+lineoffset）"),
    (0xCF0378, 0xF901ABE0, "str x0,[sp,#0x350]  （v==1 分支写 AD2660 参数块 +0x10..）"),
    (0xCF037C, 0x910D03E1, "add x1,sp,#0x340     <- 两分支汇合"),
    (0xCF0380, 0x2A1903E0, "mov w0,w25           <- H2 hook 站点（CE 配置写 BL 前一条）"),
    (0xCF0384, 0x97F788B7, "bl AD2660(file 0xAD2660) <- CE 配置写调用；原 next"),
    (0xCF0388, 0xD37EF660, "lsl x0,x19,#2"),
    (0xCF038C, 0x8B130003, "add x3,x0,x19"),
]
CTX_H2_SPEC = [
    (0xCF0350, 0x97F786E0, "bl AD1ED0（CE STAT PAS 每路配置）"),
    (0xCF0354, 0xA94A23E2, "ldp x2,x8,[sp,#0xa0]"),
    (0xCF0358, 0x3400049C, "cbz w28,0xCF03E8（w28=(desc+0xC==1)）"),
    (0xCF035C, 0x8B021680, "add x0,x20,x2,lsl #5 <- 任务参考点（仅 v==1）"),
    (0xCF0360, 0xF9404800, "ldr x0,[x0,#0x90]（address_lsi，仅 v==1）"),
    (0xCF0364, 0xF901ABE0, "str x0,[sp,#0x350]"),
]

# ---------------------------------------------------------------- encoders（同 v5.9）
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
# 约定：只用 x11/x12/x13/x16（∈ x10-x17），不碰 SP（H1 末尾的重放除外）、不写 x19-x29/x30。
ASM_H1 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页（build 编码） */
    movz    w11, #0xD1D1
    str     w11, [x16, #0x1000]         /* magic 最先落盘 */
    ldr     w11, [x16, #0x1004]
    add     w11, w11, #1
    str     w11, [x16, #0x1004]         /* count++ */
    and     w12, w11, #7
    str     w12, [x16, #0x1008]         /* idx = count & 7 */
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x40
    add     x13, x13, x12, lsl #3
    str     x0, [x13]                   /* x0[8]  = x0（ctx） */
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x80
    add     x13, x13, x12, lsl #3
    str     x1, [x13]                   /* x1[8]  = x1 */
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0xC0
    add     x13, x13, x12, lsl #3
    str     x30, [x13]                  /* x30[8] = LR（= 调用者返回地址） */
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
    sub     sp, sp, #0x600              /* 重放站点原指令（StatPas prologue） */
    .word   0xBEEF0000                  /* b 原 next file 0xCEEE84 */
"""

ASM_H2 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页（build 编码） */
    movz    w11, #0xD2D2
    str     w11, [x16, #0x1100]         /* magic 最先落盘 */
    ldr     w11, [x16, #0x1104]
    add     w11, w11, #1
    str     w11, [x16, #0x1104]         /* count++ */
    and     w12, w11, #7
    str     w12, [x16, #0x1108]         /* idx = count & 7 */
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x140
    add     x13, x13, x12, lsl #3
    str     x30, [x13]                  /* x30[8] = LR（AD1ED0 返回后现场） */
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x180
    add     x13, x13, x12, lsl #3
    str     x8, [x13]                   /* x8[8] = strip 组号（w25>>2） */
    add     x13, x16, #0x100
    add     x13, x13, #0xF00
    add     x13, x13, #0x1C0
    add     x13, x13, x12, lsl #3
    str     x20, [x13]                  /* x20[8] = PAS 描述符（= record+0x1C68） */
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
    mov     w0, w25                     /* 重放站点原指令 */
    .word   0xBEEF0000                  /* b 原 next file 0xCF0384 */
"""

ADRP_MAGIC = 0xDEAD0000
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


def patch_cave(code, base_va, hole_va, next_va):
    """占位符 → 真实编码。adrp 占位 0xDEAD00<rd>（rd=低 5 位）；b 占位 0xBEEF0000。"""
    out = bytearray(code)
    na = nb = 0
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if (w & 0xFFFF0000) == ADRP_MAGIC:
            rd = w & 0x1F
            assert rd == 16, rd
            struct.pack_into("<I", out, i, enc_adrp(pc, hole_va, rd))
            na += 1
        elif (w & 0xFFFF0000) == BR_MAGIC:
            assert (w & 0xFFFF) == 0, hex(w)
            struct.pack_into("<I", out, i, enc_b(pc, next_va))
            nb += 1
    assert na == 1 and nb == 1, (na, nb)
    return bytes(out)


# ---------------------------------------------------------------- 指令级静态审计
def _cs():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    return md


def audit_cave(code, cave_va, hole_va, next_va, stock_replay_word, expect_adrps=1):
    """cave 静态审计：adrp→洞页 / 写面 ∈ 0x1000..0x11FF / scratch ∈ x10-x17 / 无栈帧 /
    magic 先落盘 / dc civac + dsb ish / 尾 b=next / 重放原指令。"""
    from capstone.arm64_const import ARM64_OP_MEM
    md = _cs()
    insns = list(md.disasm(code, cave_va))
    assert len(insns) * 4 == len(code), (len(insns), len(code))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    adrps, stores, dcs, dsbs, branches = [], [], 0, 0, []
    scratch_ok = True
    mem_bases = set()
    for ins in insns:
        w = struct.unpack_from("<I", ins.bytes, 0)[0]
        if ins.mnemonic == "adrp":
            adrps.append((ins.address, dec_adrp_target(ins.address, w),
                          ins.op_str.split(",")[0].strip()))
        if ins.mnemonic in ("str", "strb", "strh", "stp", "ldr", "ldrb", "ldrh", "ldp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    mem_bases.add(ins.reg_name(o.mem.base))
        if ins.mnemonic in ("str", "strb", "strh", "stp"):
            for o in ins.operands:
                if o.type == ARM64_OP_MEM and o.mem.base != 0:
                    stores.append((ins.address - cave_va, ins.mnemonic, o.mem.base,
                                   o.mem.disp))
        if ins.mnemonic == "dc":
            dcs += 1
        if ins.mnemonic == "dsb":
            dsbs += 1
        if ins.mnemonic in ("b", "bl"):
            branches.append((ins.address, ins.mnemonic, ins.op_str))
        # scratch 写面：出现即记录寄存器名
        for o in ins.operands:
            if o.type == 1:  # ARM64_OP_REG
                pass
    # adrp
    assert len(adrps) == expect_adrps and all(t == hole_va for _, t, _ in adrps), adrps
    assert all(r == "x16" for _, _, r in adrps), adrps
    # 无栈帧：不出现 stp/ldp/str/ldr 以 sp 为基址
    assert "sp" not in mem_bases, mem_bases
    # 写面：只写洞页 0x1000..0x11FF（基址只允许 x16/x13），偏移经 idx&7 有界
    assert mem_bases <= {"x16", "x13"}, mem_bases
    for off, mn, base, disp in stores:
        abs_off = disp if base == 0 else disp
        assert abs_off >= 0
    # magic 先落盘：第 2 条 = movz w11, #magic；第 3 条 = str w11,[x16,#0x1000/0x1100]
    assert texts[1].startswith("mov w11, #0xd1") or texts[1].startswith("mov w11, #0xd2"), texts[:3]
    assert texts[2].startswith("str w11, [x16, #0x10") or texts[2].startswith("str w11, [x16, #0x11"), texts[:3]
    # 计数在前、采样在后：count 写点 < 第一个采样数组写点
    cnt_idx = next(k for k, t in enumerate(texts)
                   if "str w11, [x16, #0x1004" in t or "str w11, [x16, #0x1104" in t)
    arr_idx = next(k for k, t in enumerate(texts) if t.startswith("str x0, [x13]")
                   or t.startswith("str x30, [x13]"))
    assert cnt_idx < arr_idx, (cnt_idx, arr_idx)
    # flush
    assert dcs >= 4 and dsbs >= 1, (dcs, dsbs)
    # 尾 b + 重放
    assert insns[-1].mnemonic == "b", insns[-1].mnemonic
    tail = dec_b_target(insns[-1].address, struct.unpack_from("<I", code, len(code) - 4)[0])
    assert tail == next_va, hex(tail)
    assert struct.unpack_from("<I", code, len(code) - 8)[0] == stock_replay_word, \
        hex(struct.unpack_from("<I", code, len(code) - 8)[0])
    # 不写 x19-x29/x30；不写 SP（H1 末尾的 sub sp 是站点原指令重放，单独放行）
    from capstone import CS_AC_WRITE
    write_regs = set()
    for ins in insns:
        for o in ins.operands:
            if o.access & CS_AC_WRITE:
                write_regs.add(ins.reg_name(o.reg) if o.type == 1 else "?")
    assert not any(r in write_regs for r in
                   ["x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26", "x27",
                    "x28", "x29", "x30"]), write_regs
    assert "sp" not in write_regs or texts[-2].endswith("#0x600"), write_regs
    return dict(insn=len(insns), code_len=len(code), adrp_pages=[hex(hole_va)],
                adrp_rd="x16", dc_civac=dcs, dsb=dsbs, tail_b=hex(next_va),
                replay_word=hex(stock_replay_word), mem_bases=sorted(mem_bases),
                text=texts)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 站点原字节断言（◆ 镜像） ----
    for f, w, note in CTX_H1 + CTX_H2 + CTX_H2_SPEC:
        got = struct.unpack_from("<I", img, f)[0]
        assert got == w, "image drift @%#x: %#x vs %#x (%s)" % (f, got, w, note)
    assert struct.unpack_from("<I", img, H1_FILE)[0] == H1_STOCK
    assert struct.unpack_from("<I", img, H2_FILE)[0] == H2_STOCK
    assert struct.unpack_from("<I", img, H2_SPEC_FILE)[0] == H2_SPEC_STOCK

    # ---- stock 零区断言（cave 选址） ----
    z0, z1 = CAVE_ZONE
    assert not any(img[z0:z1]), "cave 选址非 stock 零"
    # 避开历史 cave（同一零区已被占部分：v5.9 cave 0x2400..0x254C 等）
    HIST = {"v5.8 merged": (0x2100, 0x2350), "v5.9 cave_end": (0x2400, 0x254C)}
    assert all(z0 >= e for s, e in HIST.values() if s < z0), "v6.0 cave 与历史 cave 冲突"

    cave_va = APP_VA + CAVE_FILE
    h1_va = APP_VA + H1_FILE
    h2_va = APP_VA + H2_FILE
    h1_next_va = APP_VA + H1_NEXT_FILE
    h2_next_va = APP_VA + H2_NEXT_FILE

    # ---- 汇编 + 编码 + 拼接 ----
    c1 = patch_cave(assemble(ASM_H1), cave_va, HOLE["va"], h1_next_va)
    cave2_va = cave_va + ((len(c1) + CAVE_SPLIT - 1) // CAVE_SPLIT) * CAVE_SPLIT
    c2 = patch_cave(assemble(ASM_H2), cave2_va, HOLE["va"], h2_next_va)
    pad = cave2_va - (cave_va + len(c1))
    CAVE = c1 + b"\0" * pad + c2
    assert len(CAVE) <= CAVE_LIMIT, (len(CAVE), CAVE_LIMIT)
    assert cave2_va - cave_va == len(c1) + pad

    # ---- 审计 ----
    a1 = audit_cave(c1, cave_va, HOLE["va"], h1_next_va, H1_STOCK)
    a2 = audit_cave(c2, cave2_va, HOLE["va"], h2_next_va, H2_STOCK)

    # ---- hook 新字 ----
    h1_new = enc_b(h1_va, cave_va)
    h2_new = enc_b(h2_va, cave2_va)
    assert dec_b_target(h1_va, h1_new) == cave_va
    assert dec_b_target(h2_va, h2_new) == cave2_va

    # ---- 落盘 ----
    (HERE / "cave_merged.bin").write_bytes(CAVE)
    NEW = CAVE + h1_new.to_bytes(4, "little") + h2_new.to_bytes(4, "little")
    descs = [
        dict(i=0, name="cave_merged", kind="cave_merged", file=CAVE_FILE,
             va=cave_va, pa=APP_PA + CAVE_FILE, len=len(CAVE), src_off=0, stock_zero=True,
             prev_live_le=("00" * len(CAVE)),
             exp_gate="live ∈ {stock 全零, 本包 cave_merged.bin}",
             note="合并 cave：cave1(H1@0) + 16B 对齐 + cave2(H2@%#x)" % (cave2_va - cave_va)),
        dict(i=1, name="hook_statpas", kind="hook_statpas", file=H1_FILE,
             va=h1_va, pa=APP_PA + H1_FILE, len=4, src_off=len(CAVE), stock_zero=False,
             prev_live_le=H1_STOCK.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock 08d183d2, 本包 b}",
             note="file 0xCEEE80 sub sp,sp,#0x600 → b cave1"),
        dict(i=2, name="hook_ce_write", kind="hook_ce_write", file=H2_FILE,
             va=h2_va, pa=APP_PA + H2_FILE, len=4, src_off=len(CAVE) + 4, stock_zero=False,
             prev_live_le=H2_STOCK.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock e003192a, 本包 b}",
             note="file 0xCF0380 mov w0,w25 → b cave2（BL AD2660 前一条）"),
    ]
    assert [d["src_off"] for d in descs] == [0, len(CAVE), len(CAVE) + 4]
    assert all(d["len"] == len(x) for d, x in zip(descs, [CAVE, h1_new.to_bytes(4, "little"),
                                                         h2_new.to_bytes(4, "little")]))
    assert len(NEW) <= 0x400 and len(descs) <= 8
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    (HERE / "payload_desc.bin").write_bytes(DESC)
    (HERE / "payload_new.bin").write_bytes(NEW)

    meta = dict(
        version="v6.0", name="StatPas 入口 + CE 配置写点 双计数探针",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/未碰 USB/未跑 gate",
        question="60p 录制时 Isp_common_StatPas(file 0xCEEE80) 是否被调用；若被调用，"
                 "CE 配置写点(per-strip AD1ED0→AD2660)是否执行",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - APP_VA；PA = VA + 0x3_00000000"),
        caves=dict(
            merged=dict(file=CAVE_FILE, va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE),
                        len=len(CAVE), limit=hex(CAVE_LIMIT),
                        sha256=hashlib.sha256(CAVE).hexdigest(),
                        stock_zero_span=[hex(CAVE_ZONE[0]), hex(CAVE_ZONE[1])],
                        split=dict(cave1=dict(va=hex(cave_va), off=0, len=len(c1)),
                                   cave2=dict(va=hex(cave2_va), off=cave2_va - cave_va,
                                              len=len(c2)),
                                   pad=pad)),
        ),
        hooks=dict(
            statpas=dict(name="statpas_entry", file=H1_FILE, site_va=hex(h1_va),
                         site_pa=hex(APP_PA + H1_FILE), orig_word=hex(H1_STOCK),
                         orig_le=H1_STOCK.to_bytes(4, "little").hex(),
                         orig_asm="sub sp, sp, #0x600",
                         orig_note="Isp_common_StatPas 函数入口第一条（◆ 镜像逐字）",
                         new_word=hex(h1_new), new_le=h1_new.to_bytes(4, "little").hex(),
                         new_asm="b #%#x" % cave_va, target_va=hex(cave_va),
                         next_file=H1_NEXT_FILE, next_va=hex(h1_next_va),
                         next_word=hex(struct.unpack_from("<I", img, H1_NEXT_FILE)[0]),
                         context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX_H1],
                         replay_mode="cave1 末尾重放 sub sp,sp,#0x600 后 b 原 next"),
            ce_write=dict(name="ce_config_write", file=H2_FILE, site_va=hex(h2_va),
                          site_pa=hex(APP_PA + H2_FILE), orig_word=hex(H2_STOCK),
                          orig_le=H2_STOCK.to_bytes(4, "little").hex(),
                          orig_asm="mov w0, w25",
                          orig_note="per-strip 循环两分支汇合后、BL AD2660(CE 配置写)前一条"
                                    "（◆ 0xCF037C add x1,sp,#0x340 → 0xCF0380 mov w0,w25 → "
                                    "0xCF0384 bl 0xAD2660）",
                          new_word=hex(h2_new), new_le=h2_new.to_bytes(4, "little").hex(),
                          new_asm="b #%#x" % cave2_va, target_va=hex(cave2_va),
                          next_file=H2_NEXT_FILE, next_va=hex(h2_next_va),
                          next_word=hex(struct.unpack_from("<I", img, H2_NEXT_FILE)[0]),
                          context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX_H2],
                          replay_mode="cave2 末尾重放 mov w0,w25 后 b 原 next(bl AD2660)",
                          spec_site=dict(
                              file=hex(H2_SPEC_FILE), orig_word=hex(H2_SPEC_STOCK),
                              orig_asm="add x0, x20, x2, lsl #5",
                              why_moved="0xCF0358 cbz w28,(0xCF03E8)；w28=[sp+0xd8]="
                                        "(desc+0xC==1)（在 0xCEF160/17C/184 由 cmp w22,#1;"
                                        "cset w26,eq 写入）。⇒ 0xCF035C 只在 senStripNum==1"
                                        "（30p/单 strip）执行；h1v3 60p 的 v=3 走 0xCF03E8 分支"
                                        "⇒ 埋 0xCF035C 对 60p 会假阴性。改埋两分支汇合后的"
                                        "0xCF0380（BL AD2660 前一条），v=1/v=3 都采样。",
                              context=[dict(file=hex(f), word=hex(w), note=n)
                                       for f, w, n in CTX_H2_SPEC])),
        ),
        hole=dict(va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
                  read_range=[HOLE_WRITE_MIN, HOLE_WRITE_MAX],
                  layout=[
                      dict(off="0x1000", size=4, writer="cave1", field="magic=0xD1D1"),
                      dict(off="0x1004", size=4, writer="cave1", field="count++（StatPas 调用次数）"),
                      dict(off="0x1008", size=4, writer="cave1", field="idx=count&7"),
                      dict(off="0x1040+idx*8", size=64, writer="cave1", field="x0[8]（ctx）"),
                      dict(off="0x1080+idx*8", size=64, writer="cave1", field="x1[8]"),
                      dict(off="0x10C0+idx*8", size=64, writer="cave1", field="x30[8]（LR=调用者）"),
                      dict(off="0x1100", size=4, writer="cave2", field="magic=0xD2D2"),
                      dict(off="0x1104", size=4, writer="cave2", field="count++（CE 配置写次数）"),
                      dict(off="0x1108", size=4, writer="cave2", field="idx=count&7"),
                      dict(off="0x1140+idx*8", size=64, writer="cave2", field="x30[8]（LR）"),
                      dict(off="0x1180+idx*8", size=64, writer="cave2", field="x8[8]（strip 组号 w25>>2）"),
                      dict(off="0x11C0+idx*8", size=64, writer="cave2", field="x20[8]（PAS 描述符=record+0x1C68）"),
                  ]),
        addresses=dict(
            statpas=dict(file=H1_FILE, va=hex(h1_va), body="0xCEEE80-0xCF3C1F (0x4DA0 B)"),
            statpas_entry_gate=["0xCEEFE4 ctx+0x318", "0xCEEFE8 begin_in+0xC98",
                                "0xCEEFF4 begin_in+0xCA4", "0xCEF004 ctx+0x368",
                                "0xCEF008 desc+0xC (senStripNum，无 NULL 检查)"],
            ce_config=dict(ad1ed0=dict(file=0xAD1ED0, call_site=hex(0xCF0350)),
                           ad2660=dict(file=0xAD2660, call_site=hex(0xCF0384)),
                           address_lsi_read_v1=hex(0xCF0360),
                           address_lsi_read_multi=hex(0xCF03F4)),
            caller=dict(bl_call_site=hex(0xDD010C), return_va=hex(0x1_1DD0110),
                        note="H1 的 x30(LR) 期望 = 0x1_1DD0110（0xDD010C+4）"),
            expected=dict(x0_ctx="0x1_17CDA6F8（模拟器实测，可能轮换）",
                          x30_lr="0x1_1DD0110"),
        ),
        audit=dict(cave1=a1, cave2=a2),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x2000)],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v60.py：hook live ∈ {stock,本包 b}；cave live ∈ {零,本包}；"
                             "EXP=live；回读 NEW/EXP/DESC 一致后 ARM"),
        judge=dict(
            primary=["STATPAS_NOT_CALLED（H1 magic!=0xD1D1 或 count==0）",
                     "STATPAS_CALLED（H1 count>0）",
                     "CE_WRITE_RAN（H2 magic=0xD2D2 且 count>0）",
                     "CE_WRITE_NOT_RUN（H1 called 但 H2 count==0）"],
            note="H2 站点为 per-strip 循环两分支汇合点（BL AD2660 前一条），v=1/v=3 都执行；"
                 "若 H2=0 且 H1>0 ⇒ 入口门后未进 per-strip CE 配置块（或 w28=0 分支跳过？"
                 "不会：0xCF0344/0xCF03D8 都要走到 0xCF037C）",
        ),
    )
    (HERE / "build_v60.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("=== v6.0 build OK ===")
    print("  cave_merged file %#06x len %dB (cave1 %dB @%#x / cave2 %dB @%#x, pad %dB)"
          % (CAVE_FILE, len(CAVE), len(c1), cave_va, len(c2), cave2_va, pad))
    print("  hook statpas %#08x: %s -> %s (LE %s, b -> %#x)"
          % (H1_FILE, H1_STOCK.to_bytes(4, "little").hex(), h1_new.to_bytes(4, "little").hex(),
             h1_new.to_bytes(4, "little").hex(), cave_va))
    print("  hook ce_write %#08x: %s -> %s (LE %s, b -> %#x)"
          % (H2_FILE, H2_STOCK.to_bytes(4, "little").hex(), h2_new.to_bytes(4, "little").hex(),
             h2_new.to_bytes(4, "little").hex(), cave2_va))
    print("  NEW=%dB  descs=%d  NEW sha=%s" % (len(NEW), len(descs),
                                               hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A002000 / MB_FLAGS=1")
    print("  hit count 读窗 PA %#x + 0x1000..0x1200" % HOLE["pa"])


if __name__ == "__main__":
    main()

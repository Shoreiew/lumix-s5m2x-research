#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v62.py -- v6.2「三时序记录对照探针」构建（纯离线；不连相机/不碰 USB）

问题：fill 写者（memcpy 到 record+0x1C68、门 record+0x1C6C=msg+4）、Begin
memset(record,0,0x22B8)、End 读门（0xD40758）三者在同一轮录制中的记录身份与门值
关系，裁决 record+0x1C68/+0x1C6C 在 End 时为 0 的机理。

复用已安装的 v6.1 H6（End 时刻，file 0xD40758，洞 0x1510 record 数组 /
0x1550 u32[rec+0x1C68] / 0x1570 u32[rec+0x1C6C]），本包新增两个只读采样点：
  H8 fill-post   file 0xD4BCD0  `mov x1,#0x2200`（LE 014084d2 = 0xD2844001）
                 = 写者 0xD4BB90 内 memcpy(record+0x1C68, msg, 0x120) 返回后第一条
                 （上下文 0xD4BCAC mov w0,#0x22B8 / 0xD4BCB4 ldr x22,[x2,#0xF8] /
                  0xD4BCB8 umaddl x22,w1,w0,x22 / 0xD4BCCC bl memcpy）
                 x22 = 目标记录；采样 x22 / u32[+1C68] / u32[+1C6C] / u32[+C98]
  H9 begin-pre   file 0xD3B514  `mov x0,x23`（LE e00317aa = 0xAA1703E0）
                 = BeginCapturingFrame 0xD3B080 内 memset(record,0,0x22B8) 之前一条
                 （0xD3B518 bl memset；0xD3B528 memcpy(record,plan,0xD20) 只到 +0xD1F）
                 x23 = record；采样 x23 / u32[+1C6C] / u32[+C98]

cave：两 cave 合并 1 desc，file 0x2E00..0x2FF0（v6.1 用 0x2600..0x2E00），
      stock 全零断言；H8@0、H9@len(H8)。scratch 仅 x10-x17、无栈、无 SP 访问；
      deref 前范围检查：x22/x23 >> 32 的高 4 bit == 1（即 app VA 0x1_xxxxxxxx 模式）。
包：3 desc（cave + H8 hook + H9 hook），NEW <= 0x400，FLAGS=1，
    窗0 0x4_10000000..0x4_30000000，窗1 洞 0x4_1A000000..0x4_1A002000。
洞：H8 0x1800 / H9 0x1900；读 0x1500(H6)+0x1800(H8)+0x1900(H9)。掉电失效。

运行：.venv-mac/bin/python work/s9port/probe/v62/build_v62.py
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
V61 = ROOT / "work" / "s9port" / "probe" / "v61"

# ---------------- 地址常量（file = VA - APP_VA；PA = VA + 0x3_00000000） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILE = 0x2E00                      # 合并 cave 起点（v6.1 用 0x2600..0x2E00）
CAVE_END_LIMIT = 0x2FF0                 # 任务指定 cave 区 0x2E00..0x2FF0
CAVE_LIMIT = CAVE_END_LIMIT - CAVE_FILE  # 0x1F0
STOCK_ZERO = (0x1B78, 0x3000)           # 镜像 stock 全零区（build 断言）
V61_CAVE = (0x2600, 0x2E00)             # v6.1 cave（不得重叠）
NEW_LIMIT = 0x400
DESC_LIMIT = 8
HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
READ_BEGIN, READ_END = 0x1500, 0x1A00   # 读窗并集：H6 End + H8 + H9
WIN0 = (0x4_10000000, 0x4_30000000)
WIN1 = (HOLE["pa"], HOLE["pa"] + 0x2000)

# ---------------- 两个 hook 站点（原字节从镜像断言） ----------------
HOOKS = {
    "H8": dict(name="fill-post", file=0xD4BCD0, orig=0xD2844001,   # mov x1,#0x2200
               orig_asm="mov x1, #0x2200", next_file=0xD4BCD4,
               next_word=0x8B0102C1,                                # add x1,x22,x1
               replay=0xD2844001),
    "H9": dict(name="begin-pre", file=0xD3B514, orig=0xAA1703E0,   # mov x0,x23
               orig_asm="mov x0, x23", next_file=0xD3B518,
               next_word=0x97CB1351,                                # bl memset(veneer)
               replay=0xAA1703E0),
}
SITE_ORDER = ["H8", "H9"]

# 站点上下文逐字断言（防镜像漂移）
CTX = {
    "H8": [
        (0xD4BCAC, 0x52845700, "mov w0,#0x22B8（记录大小）"),
        (0xD4BCB0, 0xB0000002, "adrp x2,#0x1_1D782000"),
        (0xD4BCB4, 0xF9407C56, "ldr x22,[x2,#0xF8]  ← u64[VA 0x1_1D7820F8] 池全局指针"),
        (0xD4BCB8, 0x9BA05836, "umaddl x22,w1,w0,x22  ← 池基+idx*0x22B8"),
        (0xD4BCBC, 0xD2802402, "mov x2,#0x120"),
        (0xD4BCC0, 0xAA1303E1, "mov x1,x19（msg）"),
        (0xD4BCC4, 0xD2838D00, "mov x0,#0x1C68"),
        (0xD4BCC8, 0x8B0002C0, "add x0,x22,x0"),
        (0xD4BCCC, 0x97CAD4F6, "bl memcpy（veneer 0x1_1CA370A4）"),
        (0xD4BCD0, 0xD2844001, "mov x1,#0x2200  <- H8 站点（memcpy 后）"),
        (0xD4BCD4, 0x8B0102C1, "add x1,x22,x1（原 next）"),
        (0xD4BCD8, 0xF910BED5, "str x21,[x22,#0x2178]"),
    ],
    "H9": [
        (0xD3B4EC, 0xD2845702, "mov x2,#0x22b8（memset 长度=记录大小，x23=池+idx*0x22B8）"),
        (0xD3B4F8, 0x52800001, "mov w1,#0（memset 值）"),
        (0xD3B510, 0x2A000273, "orr w19,w19,w0"),
        (0xD3B514, 0xAA1703E0, "mov x0,x23  <- H9 站点（x23=record，memset 前）"),
        (0xD3B518, 0x97CB1351, "bl memset（veneer 0x1_1CA3625C）"),
        (0xD3B51C, 0xD281A402, "mov x2,#0xD20（Begin memcpy 长度，+0x1C68 在其外）"),
        (0xD3B520, 0xAA1403E1, "mov x1,x20（plan）"),
        (0xD3B524, 0xAA1703E0, "mov x0,x23（record）"),
        (0xD3B528, 0x97CB16DF, "bl memcpy（veneer 0x1_1CA370A4）"),
    ],
}

# ---------------- 洞字段布局（各数组 8 深，槽 s = count & 7） ----------------
H8D = dict(magic=0x1800, count=0x1804, idx=0x1808,
           x22=0x1840, u1c68=0x1880, u1c6c=0x18A0, c98=0x18C0)
H9D = dict(magic=0x1900, count=0x1904, idx=0x1908,
           x23=0x1940, u1c6c=0x1980, c98=0x19A0)
# v6.1 H6（已安装；本包只读不改）：End file 0xD40758
H6D = dict(magic=0x1500, count=0x1504, idx=0x1508,
           x24=0x1510, u1c68=0x1550, u1c6c=0x1570, c98=0x1590)
MAGIC = dict(H8=0xD8D8, H9=0xD9D9, H6=0xD6D6)
IDX_MASK = 7
ZONE = dict(H8=(0x1800, 0x1900), H9=(0x1900, 0x1A00))

# ================================================================ cave 汇编
# 约定：只用 x10-x17 scratch（调用者保存）；不动 x0-x9/x18-x30/SP；无栈；
#       magic/count 先落盘并立刻 dc civac + dsb ish；最后统一 flush 区 + dsb；
#       范围检查（(ptr>>32)&0xF == 1）在所有 deref 之前；重放原指令后 b 原 next。
ASM_H8 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页 0x1_1A000000（build 编码） */
    add     x14, x16, #0x1000           /* H8 magic/count/idx 行 = 洞+0x1800（imm12 分两步） */
    add     x14, x14, #0x800
    movz    w11, #0xD8D8
    str     w11, [x14]
    ldr     w11, [x14, #4]
    add     w11, w11, #1
    str     w11, [x14, #4]
    and     w12, w11, #7                /* idx = count & 7 */
    str     w12, [x14, #8]
    dc      civac, x14                  /* magic/count 先落盘 */
    dsb     ish
    add     x13, x16, x12, lsl #3
    str     x22, [x13, #0x1840]         /* 0x1840+idx*8 = x22（目标记录，非 deref） */
    lsr     x13, x22, #32               /* 范围检查：(x22>>32)&0xF == 1 */
    and     x13, x13, #0xF
    cmp     x13, #1
    b.ne    1f
    add     x13, x16, x12, lsl #2
    ldr     w11, [x22, #0x1C68]         /* fill memcpy 目标首字 */
    str     w11, [x13, #0x1880]
    ldr     w11, [x22, #0x1C6C]         /* 门 = msg+4 */
    str     w11, [x13, #0x18A0]
    ldr     w11, [x22, #0xC98]          /* pas[0].output_enable 交叉核对 */
    str     w11, [x13, #0x18C0]
1:  add     x13, x14, #0x100             /* flush 终点 0x1800+0x100 = 0x1900 */
2:  dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x13
    b.lo    2b
    dsb     ish
    .word   0xD2844001                  /* 重放原指令 mov x1,#0x2200 */
    .word   0xBEEF0000                  /* b 原 next file 0xD4BCD4（build 编码） */
"""

ASM_H9 = r"""
.text
.global _start
_start:
    .word   0xDEAD0010                  /* adrp x16, 洞页 0x1_1A000000（build 编码） */
    add     x14, x16, #0x1000           /* H9 magic/count/idx 行 = 洞+0x1900（imm12 分两步） */
    add     x14, x14, #0x900
    movz    w11, #0xD9D9
    str     w11, [x14]
    ldr     w11, [x14, #4]
    add     w11, w11, #1
    str     w11, [x14, #4]
    and     w12, w11, #7
    str     w12, [x14, #8]
    dc      civac, x14
    dsb     ish
    add     x13, x16, x12, lsl #3
    str     x23, [x13, #0x1940]         /* 0x1940+idx*8 = x23（Begin record） */
    lsr     x13, x23, #32               /* 范围检查：(x23>>32)&0xF == 1 */
    and     x13, x13, #0xF
    cmp     x13, #1
    b.ne    1f
    add     x13, x16, x12, lsl #2
    ldr     w11, [x23, #0x1C6C]         /* Begin memset 之前的门值 */
    str     w11, [x13, #0x1980]
    ldr     w11, [x23, #0xC98]
    str     w11, [x13, #0x19A0]
1:  add     x13, x14, #0xC0              /* flush 终点 0x1900+0xC0 = 0x19C0（3 行） */
2:  dc      civac, x14
    add     x14, x14, #0x40
    cmp     x14, x13
    b.lo    2b
    dsb     ish
    .word   0xAA1703E0                  /* 重放原指令 mov x0,x23 */
    .word   0xBEEF0000                  /* b 原 next file 0xD3B518（build 编码） */
"""

ADRP_HOLE = 0xDEAD0010
B_NEXT = 0xBEEF0000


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


def patch_cave(code, base_va, next_va):
    """占位符 -> 真实编码（adrp 洞页 / 尾部 b 原 next）。"""
    out = bytearray(code)
    na = nb = 0
    for i in range(0, len(out), 4):
        w = struct.unpack_from("<I", out, i)[0]
        pc = base_va + i
        if w == ADRP_HOLE:
            struct.pack_into("<I", out, i, enc_adrp(pc, HOLE["va"], 16))
            na += 1
        elif w == B_NEXT:
            struct.pack_into("<I", out, i, enc_b(pc, next_va))
            nb += 1
    assert na == 1 and nb == 1, (na, nb)
    return bytes(out)


# ---------------------------------------------------------------- 静态审计
def _cs():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    return md


def audit_cave(code, cave_va, tag, next_va):
    from capstone.arm64_const import ARM64_OP_MEM
    md = _cs()
    ins = list(md.disasm(code, cave_va))
    assert len(ins) * 4 == len(code), (tag, len(ins), len(code))
    is8 = tag == "H8"
    ptr = "x22" if is8 else "x23"
    zone = ZONE[tag]
    texts = ["%s %s" % (i.mnemonic, i.op_str.replace(" ", "")) for i in ins]

    # 1) 首条 adrp = 洞页；无其它 adrp
    adrps = [(i, x.operands[1].imm) for i, x in enumerate(ins) if x.mnemonic == "adrp"]
    assert len(adrps) == 1 and adrps[0][1] == HOLE["va"], (tag, adrps)
    # 2) magic 常量 + magic/count/idx 先落盘（store 在首个 dc 之前）
    mv = MAGIC[tag]
    mi = next(i for i, t in enumerate(texts)
              if t in ("mov w11,#0x%x" % mv, "movz w11,#0x%x" % mv))
    assert texts[mi + 1] == "str w11,[x14]", (tag, texts[mi + 1])
    dc_idx = [i for i, x in enumerate(ins) if x.mnemonic == "dc"]
    dsb_idx = [i for i, x in enumerate(ins) if x.mnemonic == "dsb"]
    assert len(dc_idx) == 2, (tag, dc_idx)   # 早刷 1 条 + flush 循环内 1 条（静态）
    assert len(dsb_idx) == 2, (tag, dsb_idx)
    assert dc_idx[0] < dsb_idx[0] < dc_idx[-1] < dsb_idx[1], (tag, dc_idx, dsb_idx)
    assert mi < dc_idx[0], (tag, mi, dc_idx[0])
    # 3) 槽基址 / flush 终点
    assert "add x14,x16,#1,lsl#12" in texts, tag
    assert "add x14,x14,#0x%x" % (0x800 if is8 else 0x900) in texts, tag
    assert "add x13,x16,x12,lsl#3" in texts, tag
    assert "add x13,x14,#0x%x" % (0x100 if is8 else 0xC0) in texts, tag
    if is8:
        assert "add x13,x16,x12,lsl#2" in texts, tag
    # 4) 范围检查序列 + deref 全在其后
    gi = next(i for i, t in enumerate(texts) if t == "lsr x13,%s,#0x20" % ptr)
    assert texts[gi + 1] == "and x13,x13,#0xf", (tag, texts[gi:gi + 2])
    assert texts[gi + 2] == "cmp x13,#1" and ins[gi + 3].mnemonic == "b.ne", \
        (tag, texts[gi:gi + 4])
    assert dc_idx[0] < gi, (tag, dc_idx[0], gi)
    # 5) 内存基址白名单 + 写面窗口 + deref 清单
    bases, stores, deref = set(), [], []
    for i, x in enumerate(ins):
        for o in x.operands:
            if o.type != ARM64_OP_MEM or o.mem.base == 0:
                continue
            b = x.reg_name(o.mem.base)
            bases.add(b)
            if x.mnemonic.startswith("st"):
                stores.append((i, b, o.mem.disp))
            elif b == ptr:
                deref.append((i, o.mem.disp, x.mnemonic))
    assert bases <= {"x16", "x14", "x13", ptr}, (tag, bases)
    want_stores = ([("x14", 0), ("x14", 4), ("x14", 8), ("x13", 0x1840),
                    ("x13", 0x1880), ("x13", 0x18A0), ("x13", 0x18C0)] if is8 else
                   [("x14", 0), ("x14", 4), ("x14", 8), ("x13", 0x1940),
                    ("x13", 0x1980), ("x13", 0x19A0)])
    assert sorted((b, d) for _, b, d in stores) == sorted(want_stores), \
        (tag, sorted((b, hex(d)) for _, b, d in stores))
    for _, b, d in stores:
        abs_off = (zone[0] + d) if b == "x14" else d
        assert zone[0] <= abs_off < zone[1], \
            (tag, b, hex(d), hex(abs_off), [hex(z) for z in zone])
    assert deref and min(i for i, _, _ in deref) > gi, (tag, deref)
    _lhs = sorted((d, m) for _, d, m in deref)
    _rhs = sorted([(0x1C68, "ldr"), (0x1C6C, "ldr"), (0xC98, "ldr")] if is8 else
                  [(0x1C6C, "ldr"), (0xC98, "ldr")])
    assert _lhs == _rhs, (tag, _lhs, _rhs, is8)
    # 6) 寄存器写面：只 x10-x17 + 重放语义寄存器
    from capstone import CS_AC_WRITE
    from capstone.arm64_const import ARM64_OP_REG
    writes = set()
    for x in ins:
        for o in x.operands:
            if o.type == ARM64_OP_REG and (o.access & CS_AC_WRITE):
                writes.add(x.reg_name(o.reg))
    forbidden = {"x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9",
                 "x18", "x19", "x20", "x21", "x22", "x23", "x24", "x25", "x26",
                 "x27", "x28", "x29", "x30", "sp", "xzr"}
    forbidden -= ({"x1"} if is8 else {"x0"})
    assert not (writes & forbidden), (tag, sorted(writes & forbidden))
    # 7) 无栈 / 无系统寄存器写
    assert not any("[sp" in t or "sp," in t for t in texts), tag
    assert not any(x.mnemonic == "msr" for x in ins), tag
    # 8) 条件分支只在 cave 内；重放 + 尾 b
    for i, x in enumerate(ins):
        if x.mnemonic.startswith("b."):
            t = x.operands[-1].imm
            assert cave_va <= t < cave_va + len(code), (tag, hex(t))
    replay = struct.unpack_from("<I", code, len(code) - 8)[0]
    assert replay == HOOKS[tag]["replay"], (tag, hex(replay))
    assert ins[-2].mnemonic == "mov" and ins[-1].mnemonic == "b", (tag, ins[-2:])
    tail = dec_b_target(ins[-1].address, struct.unpack_from("<I", code, len(code) - 4)[0])
    assert tail == next_va, (tag, hex(tail), hex(next_va))
    return dict(insn=len(ins), code_len=len(code),
                adrp_pages=[hex(HOLE["va"])],
                dc_civac=(1 + (4 if is8 else 3)), dc_static=len(dc_idx), dsb=len(dsb_idx),
                guard="(ptr>>32)&0xF == 1（app VA 0x1_xxxxxxxx 模式）",
                deref_offsets=[hex(d) for _, d, _ in deref],
                store_offsets=[hex(d) for _, _, d in stores],
                replay=hex(replay), replay_asm=HOOKS[tag]["orig_asm"],
                tail_b=hex(tail), mem_bases=sorted(bases),
                write_regs=sorted(writes), text=texts)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 0) 站点原字节 + 上下文（◆ 镜像断言） ----
    sites = {}
    for tag in SITE_ORDER:
        h = HOOKS[tag]
        got = struct.unpack_from("<I", img, h["file"])[0]
        assert got == h["orig"], "image drift %s @%#x: %#x != %#x" % (tag, h["file"], got, h["orig"])
        nw = struct.unpack_from("<I", img, h["next_file"])[0]
        assert nw == h["next_word"], (tag, hex(nw), hex(h["next_word"]))
        sites[tag] = dict(site_va=APP_VA + h["file"], site_pa=APP_PA + h["file"],
                          next_va=APP_VA + h["next_file"])
        for f, w, note in CTX[tag]:
            aw = struct.unpack_from("<I", img, f)[0]
            assert aw == w, "ctx drift %s @%#x: %#x != %#x (%s)" % (tag, f, aw, w, note)

    # ---- 1) cave 选址（stock 全零断言） ----
    assert not any(img[STOCK_ZERO[0]:STOCK_ZERO[1]]), "stock 零区 0x1B78..0x3000 非全零"
    assert CAVE_FILE >= V61_CAVE[1], "与 v6.1 cave 0x2600..0x2E00 重叠"
    zspan = img[CAVE_FILE:CAVE_END_LIMIT]
    assert not any(zspan), "cave 区 0x2E00..0x2FF0 非 stock 全零"
    assert not any(img[CAVE_FILE:CAVE_END_LIMIT]), "cave 区 stock 零断言失败"

    # ---- 2) 汇编 + 编码 + 审计 + 合并 ----
    nxt = {"H8": sites["H8"]["next_va"], "H9": sites["H9"]["next_va"]}
    caves, audits, parts = {}, {}, {}
    off = 0
    for tag, asm in (("H8", ASM_H8), ("H9", ASM_H9)):
        va = APP_VA + CAVE_FILE + off
        code = patch_cave(assemble(asm), va, nxt[tag])
        assert len(code) % 4 == 0
        aud = audit_cave(code, va, tag, nxt[tag])
        parts[tag] = code
        caves[tag] = dict(off=off, va=va, len=len(code), insn=aud["insn"],
                          sha256=hashlib.sha256(code).hexdigest())
        audits[tag] = aud
        off += len(code)
    cave = parts["H8"] + parts["H9"]
    assert len(cave) == off <= CAVE_LIMIT, (len(cave), CAVE_LIMIT)
    cave_va = APP_VA + CAVE_FILE
    cave_pa = APP_PA + CAVE_FILE
    assert not any(img[CAVE_FILE:CAVE_FILE + len(cave)])

    # ---- 3) hook 新字（b cave） ----
    hooks = {}
    for tag in SITE_ORDER:
        st = sites[tag]
        tgt = caves[tag]["va"]
        new = enc_b(st["site_va"], tgt)
        assert dec_b_target(st["site_va"], new) == tgt
        hooks[tag] = dict(file=HOOKS[tag]["file"], name=HOOKS[tag]["name"],
                          site_va=st["site_va"], site_pa=st["site_pa"],
                          orig_word=HOOKS[tag]["orig"],
                          orig_le=HOOKS[tag]["orig"].to_bytes(4, "little").hex(),
                          new_word=new, new_le=new.to_bytes(4, "little").hex(),
                          target_va=tgt, target_cave=tag + "@0x%x" % caves[tag]["off"],
                          next_file=HOOKS[tag]["next_file"], next_va=st["next_va"],
                          next_word=HOOKS[tag]["next_word"],
                          magic=MAGIC[tag], hole=ZONE[tag][0],
                          replay_word=HOOKS[tag]["replay"],
                          replay_le=HOOKS[tag]["replay"].to_bytes(4, "little").hex())

    # ---- 4) 3 desc 包（cave + H8 + H9） ----
    NEW = cave + struct.pack("<I", hooks["H8"]["new_word"]) + \
        struct.pack("<I", hooks["H9"]["new_word"])
    assert len(NEW) <= NEW_LIMIT, len(NEW)
    descs = [
        dict(i=0, name="cave_v62", kind="cave", file=CAVE_FILE, va=cave_va, pa=cave_pa,
             len=len(cave), src_off=0, stock_zero=True,
             split={t: dict(off=caves[t]["off"], va=caves[t]["va"], len=caves[t]["len"])
                    for t in SITE_ORDER},
             gate="live ∈ {stock 全零, 本包 cave_v62}"),
        dict(i=1, name="hook_h8", kind="hook_h8", file=hooks["H8"]["file"],
             va=hooks["H8"]["site_va"], pa=hooks["H8"]["site_pa"], len=4,
             src_off=len(cave), stock_zero=False,
             gate="live ∈ {stock %s, 本包 b}" % hooks["H8"]["orig_le"]),
        dict(i=2, name="hook_h9", kind="hook_h9", file=hooks["H9"]["file"],
             va=hooks["H9"]["site_va"], pa=hooks["H9"]["site_pa"], len=4,
             src_off=len(cave) + 4, stock_zero=False,
             gate="live ∈ {stock %s, 本包 b}" % hooks["H9"]["orig_le"]),
    ]
    assert [d["src_off"] for d in descs] == [0, len(cave), len(cave) + 4]
    assert descs[0]["va"] == cave_va and descs[0]["pa"] == cave_pa
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    for d in descs:
        assert WIN0[0] <= d["pa"] < WIN0[1]

    # ---- 5) v6.1 H6 End 洞交叉核对（已安装包，本包只读） ----
    h6_note = dict(source="v6.1 build_v61.json（已安装 H6 hook file 0xD40758）",
                   magic=hex(MAGIC["H6"]), count=hex(H6D["count"]),
                   records=hex(H6D["x24"]), u1c68=hex(H6D["u1c68"]),
                   u1c6c=hex(H6D["u1c6c"]), c98=hex(H6D["c98"]),
                   slots=8, idx_rule="slot = count & 7（先 ++ 再取槽，首次写槽 1）")
    if (V61 / "build_v61.json").exists():
        m61 = json.loads((V61 / "build_v61.json").read_text())
        h6 = m61["hooks"]["H6"]
        assert int(h6["magic"], 16) == MAGIC["H6"], h6["magic"]
        lay = {int(x["off"], 16): x for x in m61["hole"]["layout"]}
        for off, want in ((H6D["magic"], "D6D6"), (H6D["count"], None), (H6D["idx"], None),
                          (H6D["x24"], "x24"), (H6D["u1c68"], "f1c68"),
                          (H6D["u1c6c"], "f1c6c"), (H6D["c98"], "fc98")):
            assert off in lay, (hex(off), sorted(hex(k) for k in lay))
        assert lay[H6D["x24"]]["field"] == "x24"
        assert lay[H6D["u1c68"]]["field"] == "f1c68"
        assert lay[H6D["u1c6c"]]["field"] == "f1c6c"
        h6_note["cross_check"] = "v6.1 json 布局字段逐项一致 OK"
    else:
        h6_note["cross_check"] = "v6.1 json 不在（使用内嵌布局）"

    # ---- 6) 写产物 ----
    (HERE / "cave_v62.bin").write_bytes(cave)
    (HERE / "payload_desc.bin").write_bytes(DESC)
    (HERE / "payload_new.bin").write_bytes(NEW)

    def hx(v):
        return hex(v)

    hole_fields = []
    for tag, D, fields in (
            ("H8", H8D, dict(magic=MAGIC["H8"], count=None, idx=None,
                             x22="x22 目标记录 8×u64",
                             u1c68="u32[x22+0x1C68] 8×u32（fill memcpy 结果）",
                             u1c6c="u32[x22+0x1C6C] 8×u32（门=msg+4）",
                             c98="u32[x22+0xC98] 8×u32")),
            ("H9", H9D, dict(magic=MAGIC["H9"], count=None, idx=None,
                             x23="x23 Begin record 8×u64",
                             u1c6c="u32[x23+0x1C6C] 8×u32（memset 前门值）",
                             c98="u32[x23+0xC98] 8×u32"))):
        for k, off in D.items():
            if k in ("magic", "count", "idx", "x22", "x23", "u1c68", "u1c6c", "c98"):
                nm = {"magic": "magic", "count": "count", "idx": "idx",
                      "x22": "x22", "x23": "x23", "u1c68": "u1c68",
                      "u1c6c": "u1c6c", "c98": "c98"}[k]
                size = (8 if k in ("x22", "x23") else 4) * (8 if k in
                        ("x22", "x23", "u1c68", "u1c6c", "c98") else 1)
                hole_fields.append(dict(hook=tag, field=nm, off=hex(off), size=size,
                                        value=(hex(fields[k]) if isinstance(fields[k], int)
                                               else fields.get(k, nm))))
        hole_fields.append(dict(hook=tag, field="zone", off=hex(ZONE[tag][0]),
                                size=hex(ZONE[tag][1] - ZONE[tag][0]),
                                value="本 hook 只写自己的 0x100 区"))
    hole_fields.append(dict(hook="H6", field="magic", off=hex(H6D["magic"]), size=4,
                            value=hex(MAGIC["H6"]) + "（v6.1 已安装）"))
    for nm, off, size in (("x24", H6D["x24"], 64), ("u1c68", H6D["u1c68"], 32),
                          ("u1c6c", H6D["u1c6c"], 32), ("c98", H6D["c98"], 32)):
        hole_fields.append(dict(hook="H6", field=nm, off=hex(off), size=size,
                                value="v6.1 End 采样（本包只读）"))

    meta = dict(
        version="v6.2",
        name="三时序记录对照探针（fill-post / begin-pre / v6.1 End）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/未碰 USB/未写固件",
        question="fill 写 gate=1 的记录在 Begin memset 后 / End 时是否同一条，门为何在 End 为 0",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 file_rule="file = VA - 0x1_1CA36000；PA = VA + 0x3_00000000"),
        hole=dict(va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
                  read_range=[READ_BEGIN, READ_END],
                  read_windows=[[hex(0x1500), hex(0x1600)], [hex(0x1800), hex(0x1900)],
                                [hex(0x1900), hex(0x1A00)]],
                  write_zones=dict(H8=[hex(ZONE["H8"][0]), hex(ZONE["H8"][1])],
                                   H9=[hex(ZONE["H9"][0]), hex(ZONE["H9"][1])]),
                  fields=hole_fields),
        caves=dict(merged=dict(file=CAVE_FILE, va=hex(cave_va), pa=hex(cave_pa),
                               len=len(cave), limit=hex(CAVE_LIMIT),
                               sha256=hashlib.sha256(cave).hexdigest(),
                               stock_zero_span=[hex(CAVE_FILE), hex(CAVE_END_LIMIT)],
                               split={t: dict(off=caves[t]["off"], va=hex(caves[t]["va"]),
                                              len=caves[t]["len"], insn=caves[t]["insn"])
                                      for t in SITE_ORDER})),
        hooks=hooks,
        end_hole=dict(h6_note, hook="v6.1 H6（已安装，本包只读复用）",
                      file=0xD40758, note="H6 cave 在 file 0x2800（v6.1 安装），本包不重装",
                      layout=dict(magic=H6D["magic"], count=H6D["count"], idx=H6D["idx"],
                                  records=H6D["x24"], u1c68=H6D["u1c68"],
                                  u1c6c=H6D["u1c6c"], c98=H6D["c98"])),
        audit=audits,
        sites_ctx={t: [dict(file=hex(f), word=hex(w), note=n) for f, w, n in CTX[t]]
                   for t in SITE_ORDER},
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(WIN0[0]), hex(WIN0[1])],
                   win1=[hex(WIN1[0]), hex(WIN1[1])],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="cave ∈ {stock 全零, 本包}；hook ∈ {stock, 本包 b}；"
                             "EXP=live；回读 NEW/EXP/DESC 一致后 ARM"),
        judge=dict(
            labels=["WIPE_CONFIRMED", "DIFFERENT_RECORDS", "FILL_NOT_RUN",
                    "END_NOT_SEEN", "BEGIN_NOT_RUN", "FILL_GATE_NOT_OPEN",
                    "BEGIN_GATE_CLOSED", "WIPE_NOT_CONFIRMED"],
            gate_definition="gate = u32[record+0x1C6C]；gate_open ⇔ gate != 0"
                            "（fill 写 msg+4，实测值如 0x204502xx，不要求字面 1）",
            wipe_rule="∃ record R：H8 fill 样本 u32[R+0x1C6C]!=0 且 H9 begin-pre 样本 "
                      "u32[R+0x1C6C]!=0 且 H6 End 样本 u32[R+0x1C6C]==0",
            different_rule="(H8 record 集 ∪ H9 record 集) ∩ H6 End record 集 == ∅",
            sample_semantics="槽 s = count & 7，先 ++ 再取槽；8 深环形，命中 >8 次时只保留最近 8 次",
        ),
    )
    (HERE / "build_v62.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    # ---- 7) 摘要输出 ----
    print("=== v6.2 build OK ===")
    print("  app sha256 %s… (asserted)" % sha[:16])
    for tag in SITE_ORDER:
        h, st = hooks[tag], sites[tag]
        print("  %s %-9s file %#08x  orig %s (%s)  new %s -> b %#x"
              % (tag, h["name"], h["file"], h["orig_le"], HOOKS[tag]["orig_asm"],
                 h["new_le"], h["target_va"]))
    print("  cave file %#06x len %dB sha %s…  H8@%d(%dB) H9@%d(%dB)"
          % (CAVE_FILE, len(cave), hashlib.sha256(cave).hexdigest()[:16],
             caves["H8"]["off"], caves["H8"]["len"],
             caves["H9"]["off"], caves["H9"]["len"]))
    print("  descs=%d NEW=%dB DESC=%s" % (len(descs), len(NEW), DESC.hex()))
    print("  窗0 %#x..%#x；窗1(洞) %#x..%#x；FLAGS=1" %
          (WIN0[0], WIN0[1], WIN1[0], WIN1[1]))
    print("  洞：H8 0x1800 / H9 0x1900；复用 v6.1 H6 0x1500（End file 0xD40758）")
    for tag in SITE_ORDER:
        a = audits[tag]
        print("  audit %s: %d insn / dc×%d dsb×%d / guard '%s' / deref %s / tail b %s"
              % (tag, a["insn"], a["dc_civac"], a["dsb"], a["guard"],
                 a["deref_offsets"], a["tail_b"]))


if __name__ == "__main__":
    main()

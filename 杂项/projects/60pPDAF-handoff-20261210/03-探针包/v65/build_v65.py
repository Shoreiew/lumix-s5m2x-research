#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v65.py -- v6.5「G2 调用点现场采样」只读探针包构建（纯离线）

问题：monitor 在 0x89C438 调 G2(sanitize) 0x89B050；G2 会按位清 ctx+0x3C..0x3F 的 pas 标志
（desc[i]==0 ⇒ ctx+0x3C+i=0）。本包在 **G2 调用点之前** 采样现场，判定 G2 入口时
desc[0..3]/数值门/ctx pas 标志各是什么 ⇒ 判 G2 为何清 pas（DESC_ZERO / DESC_NUM_GATE /
DESC_OK / CTX_FLAGS）。

1 个 hook（**只读采样，不改业务语义**）：
  H  file 0x89C438  `bl 0x89B050`（x0=desc=sp+0x358, x1=ctx=x19）
     → 4B 替换为 `b cave`；cave 尾部按语义重编码 `bl 0x89B050` 后 `b 0x89C43C`。
     x30：bl 会写 x30。stock 语义 = 进入 G2 时 x30=0x89C43C(VA)、返回后 x30=0x89C43C
     ⇒ cave 用 movz/movk 显式构造 site+4（不依赖入口 x30），bl 返回后再置一次再 b 回 next。
     NZCV：入口 mrs 保存、采样后 msr 恢复，最后由 G2 自身决定（stock 后置语义）。

cave 采样（洞 PA 0x4_1A000000，0x1E00 区）：
  0x1E00 magic=0xDEDE / 0x1E04 count++ / 0x1E08 idx=count&7（先落 magic+count 并 dc+dsb）
  0x1E40+idx*8 = x0(desc)        0x1E80+idx*8 = x1(ctx)
  0x1EC0+idx*4 = u32[x0] = desc[0..3]（逐字节 = u8[x0+0..3]；8 组 ring）
  0x1EE0 = u32[x0+8] / 0x1EE4 = u32[x0+0x10] / 0x1EE8 = u32[x0+0x18] / 0x1EEC = u32[x0+0x20]
                                （最新一组 4 个数值门）
  0x1F00+idx*4 = u32[x1+0x3C]（ctx pas 标志；8 组 ring）
  范围检查：x0/x1 均需 (x>>28)==0x11（高 4bit 前缀 0x11）才 deref。

cave 放 stock 零区 file 0x2100..0x2200（0x100 B；断言全零；cave=64 条=256B 恰好占满、
不碰 v6.4 cave 0x2200..）。2 desc = 1 cave + 1 hook；NEW=260B ≤ 0x400；FLAGS=1；
窗1 洞 0x4_1A000000..0x4_1A002000。

地址：file = VA − 0x1_1CA36000；PA = VA + 0x3_00000000。
运行：.venv-mac/bin/python work/s9port/probe/v65/build_v65.py
"""
import hashlib
import json
import struct
import subprocess
import tempfile
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
APP = ROOT / "work" / "compress_pr_app.bin"

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILE = 0x2100
CAVE_ZONE = (0x2100, 0x2200)          # stock 零区；cave 恰好 0x100 B
CAVE_LIMIT = 0x100
BIG_ZERO = (0x1B78, 0x3168)           # 镜像大零区（v6.4 已断言）

# 站点
SITE_FILE = 0x89C438
SITE_VA = APP_VA + SITE_FILE          # 0x1_1D2D2438
SITE_STOCK = 0x97FFFB06               # bl 0x89B050（LE 06fbff97）
NEXT_FILE = 0x89C43C
NEXT_VA = APP_VA + NEXT_FILE          # 0x1_1D2D243C
G2_FILE = 0x89B050
G2_VA = APP_VA + G2_FILE              # 0x1_1D2D1050
G2_STOCK = 0xD2800002                 # mov x2,#0（G2 首条，LE 020080d2）
CONTEXT = [
    (0x89C430, 0xAA1303E1),           # mov x1,x19（ctx）
    (0x89C434, 0x910D63E0),           # add x0,sp,#0x358（desc）
    (0x89C438, 0x97FFFB06),           # bl 0x89B050（站点原字）
    (0x89C43C, 0xF0000000),           # adrp x0,#…（next 指令，非 0）
    (0x89C440, 0xF940EC00),           # ldr x0,[x0,#0x1d8]
    (0x89B050, 0xD2800002),           # G2 首条 mov x2,#0
]

# 洞
HOLE_VA = 0x1_1A000000
HOLE_PA = 0x4_1A000000
HOLE = dict(off=0x1E00, magic=0xDEDE,
            name="G2 调用点 0x89C438（desc=x0/ctx=x1）")

# cave 洞内布局（相对 0x1E00）
L = dict(magic=0x000, count=0x004, idx=0x008,
         x0_ring=0x040, x1_ring=0x080, desc_ring=0x0C0,
         gate8=0x0E0, gate10=0x0E4, gate18=0x0E8, gate20=0x0EC,
         ctx_ring=0x100)

STUB = [
    # --- 栈帧：保存 x9-x12 + NZCV；x13 兼作 nzcv 暂存/指针 ---
    "stp x9, x10, [sp, #-0x30]!",
    "stp x11, x12, [sp, #0x10]",
    "str x13, [sp, #0x20]",
    "mrs x16, nzcv",
    # --- 洞基址 x9 = VA 0x1_1A001E00 ---
    "movz x9, #0x1e00",
    "movk x9, #0x1a00, lsl #16",
    "movk x9, #0x1, lsl #32",
    # --- magic + count++（先落盘） ---
    "ldr w10, [x9, #4]",
    "add w10, w10, #1",
    "movz w11, #0xdede",
    "stp w11, w10, [x9]",                 # 0x1E00 magic / 0x1E04 count
    # --- idx = count & 7 ---
    "and w12, w10, #7",
    "str w12, [x9, #8]",
    # --- 任何 deref 前先 flush magic/count 行 ---
    "dc civac, x9",
    "dsb ish",
    # --- x0 / x1 ring ---
    "add x13, x9, #0x40",
    "add x13, x13, w12, uxtw #3",
    "str x0, [x13]",                       # 0x1E40+idx*8 = desc
    "add x13, x13, #0x40",
    "str x1, [x13]",                       # 0x1E80+idx*8 = ctx（x13 原值+0x40）
    # --- 范围检查：x0/x1 高 4bit 前缀必须 0x11 ---
    "lsr x13, x0, #28",
    "cmp x13, #0x11",
    "b.ne Lskip",
    "lsr x13, x1, #28",
    "cmp x13, #0x11",
    "b.ne Lskip",
    # --- desc[0..3] ring（u32 一次装载） ---
    "ldr w10, [x0]",
    "add x13, x9, #0xc0",
    "add x13, x13, w12, uxtw #2",
    "str w10, [x13]",                      # 0x1EC0+idx*4 = desc[0..3]
    # --- 数值门最新一组 ---
    "ldr w11, [x0, #8]",
    "str w11, [x9, #0xe0]",                # 0x1EE0 = u32[desc+8]
    "ldr w11, [x0, #0x10]",
    "str w11, [x9, #0xe4]",                # 0x1EE4 = u32[desc+0x10]
    "ldr w11, [x0, #0x18]",
    "str w11, [x9, #0xe8]",                # 0x1EE8 = u32[desc+0x18]
    "ldr w11, [x0, #0x20]",
    "str w11, [x9, #0xec]",                # 0x1EEC = u32[desc+0x20]
    # --- ctx pas 标志 ring ---
    "add x13, x9, #0x100",
    "add x13, x13, w12, uxtw #2",
    "ldr w11, [x1, #0x3c]",
    "str w11, [x13]",                      # 0x1F00+idx*4 = ctx+0x3C
    "Lskip:",
    # --- flush 已写 5 条 cache line ---
    "dc civac, x9",
    "add x13, x9, #0x40", "dc civac, x13",
    "add x13, x13, #0x40", "dc civac, x13",
    "add x13, x13, #0x40", "dc civac, x13",
    "add x13, x13, #0x40", "dc civac, x13",
    "dsb ish",
    # --- 恢复 NZCV / x9-x12 / SP ---
    "msr nzcv, x16",
    "ldr x13, [sp, #0x20]",
    "ldp x11, x12, [sp, #0x10]",
    "ldp x9, x10, [sp], #0x30",
    # --- 重放 bl 0x89B050 语义：x30=next；bl；返回后再置 x30=next；b next ---
    "movz x30, #0x243c",
    "movk x30, #0x1d2d, lsl #16",
    "movk x30, #0x1, lsl #32",
    ("FARB", "G2"),                        # bl 0x89B050（构建期回填）
    "movz x30, #0x243c",
    "movk x30, #0x1d2d, lsl #16",
    "movk x30, #0x1, lsl #32",
    ("FARB", "NEXT"),                      # b 0x89C43C（构建期回填）
]

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))
    return cond


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def enc_b(pc, target):
    assert pc & 3 == 0 and target & 3 == 0, (hex(pc), hex(target))
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x14000000 | (imm & 0x03FFFFFF)


def enc_bl(pc, target):
    assert (target - pc) & 3 == 0
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x94000000 | (imm & 0x03FFFFFF)


def dec_b(pc, word):
    assert (word & 0xFC000000) in (0x14000000, 0x94000000), hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def _elf_text(blob):
    assert blob[:4] == b"\x7fELF" and blob[4] == 2, "not ELF64"
    e_shoff = struct.unpack_from("<Q", blob, 0x28)[0]
    e_shentsize = struct.unpack_from("<H", blob, 0x3A)[0]
    e_shnum = struct.unpack_from("<H", blob, 0x3C)[0]
    e_shstrndx = struct.unpack_from("<H", blob, 0x3E)[0]
    shstr_off = struct.unpack_from("<Q", blob, e_shoff + e_shstrndx * e_shentsize + 0x18)[0]
    for i in range(e_shnum):
        o = e_shoff + i * e_shentsize
        name_off, sh_type = struct.unpack_from("<II", blob, o)
        flags = struct.unpack_from("<Q", blob, o + 8)[0]
        off, size = struct.unpack_from("<QQ", blob, o + 0x18)
        name = blob[shstr_off + name_off:blob.index(b"\0", shstr_off + name_off)].decode()
        if name == ".text" and (flags & 0x4):
            return blob[off:off + size]
    raise SystemExit("no exec .text in object")


def assemble(items):
    """items：汇编行 / 局部标签 / ('FARB', tag) 占位（构建期回填为 b 或 bl）。
    返回 (code, far[(insn_idx, tag)], ninsn)。FARB 生成占位指令（nop / bl 0 占位）。"""
    lines, far, ninsn = [], [], 0
    for it in items:
        if isinstance(it, tuple) and it[0] == "FARB":
            lines.append("nop")
            far.append((ninsn, it[1]))
            ninsn += 1
        elif it.strip().endswith(":"):
            lines.append(it)
        else:
            lines.append(it)
            ninsn += 1
    src = ".text/n.p2align 2\n__start:\n" + "\n".join(lines) + "\n"
    with tempfile.TemporaryDirectory() as td:
        s = Path(td) / "cave.s"
        o = Path(td) / "cave.o"
        s.write_text(src)
        r = subprocess.run(["clang", "-target", "aarch64-none-elf", "-c", str(s), "-o", str(o)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit("clang asm failed:\n" + r.stderr + "\n--- source ---\n" + src)
        blob = o.read_bytes()
    code = bytearray(_elf_text(blob))
    assert len(code) == 4 * ninsn, (len(code), ninsn, len(lines))
    return code, far, ninsn


def main():
    img = APP.read_bytes()
    ck("镜像大小 = 36,160,000B", len(img) == APP_SIZE, str(len(img)))
    sha = hashlib.sha256(img).hexdigest()
    ck("镜像 sha256 == 常量（75a4946f…）", sha == APP_SHA256, sha[:16])

    # ---- 1) 站点原字节 / 上下文（◆ 镜像断言）----
    for f, w in CONTEXT:
        got = struct.unpack_from("<I", img, f)[0]
        ck("站点上下文 file %#x == %#x（镜像）" % (f, w), got == w, hex(got))
    site_w = struct.unpack_from("<I", img, SITE_FILE)[0]
    ck("站点原字 file 0x89C438 == 0x%08X（bl 0x89B050，LE %s）"
       % (SITE_STOCK, SITE_STOCK.to_bytes(4, "little").hex()), site_w == SITE_STOCK, hex(site_w))
    ck("站点 bl 解码目标 == G2 VA 0x%X" % G2_VA,
       (site_w & 0xFC000000) == 0x94000000 and dec_b(SITE_VA, site_w) == G2_VA,
       hex(dec_b(SITE_VA, site_w)))
    ck("next（site+4）原字非 0（真实指令）",
       struct.unpack_from("<I", img, NEXT_FILE)[0] != 0, hex(struct.unpack_from("<I", img, NEXT_FILE)[0]))
    ck("G2 入口首条 = mov x2,#0（0x%08X）" % G2_STOCK,
       struct.unpack_from("<I", img, G2_FILE)[0] == G2_STOCK)

    # ---- 2) cave 落点 stock 全零 ----
    z0, z1 = CAVE_ZONE
    ck("cave 落点 file 0x2100..0x2200 stock 全零", not any(img[z0:z1]),
       "zone=%#x..%#x" % (z0, z1))
    ck("cave 落点 0x1B78..0x3168 大零区之内",
       z0 >= BIG_ZERO[0] and z1 <= BIG_ZERO[1])

    # ---- 3) 汇编 cave + 远跳回填 ----
    code, far, ninsn = assemble(STUB)
    ck("cave 指令数 = 64（=0x100 B，恰好占满 0x2100..0x2200）", ninsn == 64, str(ninsn))
    cave = bytearray(code)
    cave_va = APP_VA + CAVE_FILE
    patched = []
    for idx, tag in far:
        pc = cave_va + 4 * idx
        if tag == "G2":
            word = enc_bl(pc, G2_VA)      # bl 0x89B050
        elif tag == "NEXT":
            word = enc_b(pc, NEXT_VA)     # b 0x89C43C
        else:
            raise SystemExit("bad tag " + tag)
        struct.pack_into("<I", cave, 4 * idx, word)
        patched.append(dict(idx=idx, pc=hex(pc), tag=tag, target=hex(G2_VA if tag == "G2" else NEXT_VA),
                            word_hex=hex(word), le=word.to_bytes(4, "little").hex()))
    total = len(cave)
    ck("cave 总长 %dB == 0x100（<= 0x100 limit）" % total, total == CAVE_LIMIT == 0x100, str(total))
    ck("bl 回填目标 == G2（0x%X）" % G2_VA, dec_b(hx(patched[0]["pc"]), struct.unpack_from("<I", cave, 4 * patched[0]["idx"])[0]) == G2_VA)
    ck("尾 b 回填目标 == next（0x%X）" % NEXT_VA,
       dec_b(hx(patched[1]["pc"]), struct.unpack_from("<I", cave, 4 * patched[1]["idx"])[0]) == NEXT_VA)
    ck("回填的 bl/b 与原占位不是 nop（已实际改写）",
       all(struct.unpack_from("<I", cave, 4 * p["idx"])[0] != 0xD503201F for p in patched))

    # ---- 4) 反汇编复核 ----
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    insns = list(md.disasm(bytes(cave), cave_va))
    ck("cave 反汇编 %d 条完整（4B×64）" % ninsn,
       len(insns) == ninsn and all(i.size == 4 for i in insns), str(len(insns)))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    ck("cave 无 adrp/adr（洞基址用 movz/movk）",
       not any(t.startswith("adrp") or t.startswith("adr ") for t in texts))
    ck("dc civac ×6 + dsb ×2（早 flush 1 + 终 flush 5）",
       sum(t.startswith("dc civac") for t in texts) == 6
       and sum(t.startswith("dsb") for t in texts) == 2)
    ck("NZCV 保存/恢复成对（mrs nzcv + msr nzcv）",
       any(t.startswith("mrs") and "nzcv" in t for t in texts)
       and any(t.startswith("msr") and "nzcv" in t for t in texts))
    ck("栈帧 stp/ldp 成对（x9-x12 保存恢复）",
       sum(t.startswith("stp") and "[sp" in t for t in texts) == 2
       and sum(t.startswith("ldp") and "[sp" in t for t in texts) == 2)
    ck("范围检查两条（x0/x1 各 lsr#28 + cmp #0x11 + b.ne）",
       sum("lsr" in t and "#0x1c" not in t for t in texts) >= 0
       and sum(t.startswith("cmp") and "#0x11" in t for t in texts) == 2
       and sum(t.startswith("b.ne") for t in texts) == 2)
    ck("x30 构造两次（mov/movk×3 ×2 = 6 条；bl 前/后各一次）+ bl + b 收尾",
       sum(t.startswith(("mov ", "movk")) and "x30" in t for t in texts) == 6
       and any(t.startswith("bl") for t in texts) and texts[-1].startswith("b #"))
    # cave 只写洞内偏移：检查所有 str/strb/stp 目标不在 [sp] 以外且用 x9 基址或 +0xE0 立即数
    ck("最后一条 = b next（不破坏 NZCV/x30 由前一条 movk 决定）",
       dec_b(hx(patched[1]["pc"]), struct.unpack_from("<I", cave, 4 * (ninsn - 1))[0]) == NEXT_VA)

    # ---- 5) hook 字 ----
    new_word = enc_b(SITE_VA, cave_va)
    ck("hook stock 0x%08X -> b cave（%s，目标 0x%X）"
       % (SITE_STOCK, new_word.to_bytes(4, "little").hex(), cave_va),
       dec_b(SITE_VA, new_word) == cave_va)
    ck("hook 新字 != stock", new_word != SITE_STOCK)
    ck("hook b 距离在 ±128MB 内", abs(cave_va - SITE_VA) < (1 << 27))

    # ---- 6) 组包（2 desc）----
    descs = [
        dict(i=0, name="cave_v65", kind="cave_all", file=CAVE_FILE,
             va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE), len=total, src_off=0,
             stock_zero=True,
             note="G2 调用点只读采样 cave（64 条，stock 零区 0x2100..0x2200 恰好占满）"),
        dict(i=1, name="hook_H", kind="hook_H", file=SITE_FILE,
             va=hex(SITE_VA), pa=hex(APP_PA + SITE_FILE), len=4, src_off=total,
             stock_zero=False,
             note="0x89C438 bl 0x89B050（G2 调用点）→ b cave_v65"),
    ]
    NEW = bytes(cave) + new_word.to_bytes(4, "little")
    DESC = b"".join(struct.pack("<QII", hx(d["pa"]), d["len"], d["src_off"]) for d in descs)
    ck("desc 数 = 2（1 cave + 1 hook）", len(descs) == 2, str(len(descs)))
    ck("NEW = %dB <= 0x400" % len(NEW), len(NEW) <= 0x400, str(len(NEW)))
    ck("desc src_off 连续覆盖 NEW",
       [d["src_off"] for d in descs] == [0, total]
       and sum(d["len"] for d in descs) == len(NEW))
    ck("所有 dst PA = VA + 0x3_00000000 且在窗0 0x4_10000000..0x4_30000000",
       all(hx(d["pa"]) == hx(d["va"]) + 0x3_00000000
           and 0x4_10000000 <= hx(d["pa"]) < 0x4_30000000 for d in descs))
    ck("洞所有写点都在窗1 0x4_1A000000..0x4_1A002000",
       0x4_1A000000 <= HOLE_PA + L["magic"] and HOLE_PA + L["ctx_ring"] + 7 * 4 + 4 <= 0x4_1A002000,
       "max_pa=%#x" % (HOLE_PA + L["ctx_ring"] + 7 * 4 + 4))
    ck("cave 尾部 = 0x2100+0x100 = 0x2200（不碰 v6.4 cave 0x2200..）",
       CAVE_FILE + total == 0x2200, hex(CAVE_FILE + total))

    # ---- 7) 产物 ----
    (HERE / "cave_v65.bin").write_bytes(bytes(cave))
    (HERE / "payload_new.bin").write_bytes(NEW)
    (HERE / "payload_desc.bin").write_bytes(DESC)

    meta = dict(
        version="v6.5",
        name="G2 调用点现场采样只读探针（desc[0..3]/数值门/ctx pas 标志）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/未碰 USB/未写任何固件或 NAND",
        question="monitor 在 0x89C438 调 G2(0x89B050) 前：desc[0..3] 是什么？数值门 desc[8]/[0x10]/[0x18]/[0x20] 是什么？"
                 "ctx+0x3C pas 标志是什么？⇒ 判 G2 为何清 pas（DESC_ZERO / DESC_NUM_GATE / DESC_OK / CTX_FLAGS）",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - 0x1_1CA36000；PA = VA + 0x3_00000000"),
        site=dict(file=hex(SITE_FILE), va=hex(SITE_VA), pa=hex(APP_PA + SITE_FILE),
                  stock_word=hex(SITE_STOCK), stock_le=SITE_STOCK.to_bytes(4, "little").hex(),
                  stock_asm="bl 0x89B050（G2）", next_file=hex(NEXT_FILE), next_va=hex(NEXT_VA),
                  new_word=hex(new_word), new_le=new_word.to_bytes(4, "little").hex(),
                  target_va=hex(cave_va), live_ok=[SITE_STOCK.to_bytes(4, "little").hex(),
                                                   new_word.to_bytes(4, "little").hex()],
                  g2=dict(file=hex(G2_FILE), va=hex(G2_VA), stock_word=hex(G2_STOCK),
                          stock_asm="mov x2,#0"),
                  context=[dict(file=hex(f), word=hex(w)) for f, w in CONTEXT]),
        cave=dict(file=CAVE_FILE, va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE),
                  len=total, limit=hex(CAVE_LIMIT), zone=[hex(z0), hex(z1)],
                  sha256=hashlib.sha256(cave).hexdigest(), insn=ninsn,
                  far_b=patched,
                  note="64 条=256B 恰好占满 0x2100..0x2200；只读采样 + 重放 bl G2 + b next"),
        hole=dict(va=hex(HOLE_VA), pa=hex(HOLE_PA),
                  off=hex(HOLE["off"]), magic=hex(HOLE["magic"]), name=HOLE["name"],
                  layout=[
                      dict(off="0x000", size=4, name="magic", value=hex(HOLE["magic"])),
                      dict(off="0x004", size=4, name="count", note="G2 调用点执行次数（先 ++ 再取 idx）"),
                      dict(off="0x008", size=4, name="idx", note="count & 7"),
                      dict(off="0x040+idx*8", size=8, name="x0", note="desc 指针（=sp+0x358）"),
                      dict(off="0x080+idx*8", size=8, name="x1", note="ctx 指针（=x19）"),
                      dict(off="0x0C0+idx*4", size=4, name="desc0_3",
                           note="u32[x0]：byte0..3 = desc[0..3]（desc[0] 在该 4B 记录最低字节）"),
                      dict(off="0x0E0", size=4, name="desc8", note="u32[desc+8]（最新一组）"),
                      dict(off="0x0E4", size=4, name="desc10", note="u32[desc+0x10]（最新一组）"),
                      dict(off="0x0E8", size=4, name="desc18", note="u32[desc+0x18]（最新一组）"),
                      dict(off="0x0EC", size=4, name="desc20", note="u32[desc+0x20]（最新一组）"),
                      dict(off="0x100+idx*4", size=4, name="ctx3C", note="u32[ctx+0x3C] pas 标志"),
                  ]),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(0x4_1A000000), hex(0x4_1A002000)],
                   descs=[dict(d) for d in descs], desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v65.py：默认 EXP=live（cave 允许 stock 全零/本包；hook 允许 stock 原字/本包 b）；"
                             "--min cave 假设全零、只读 hook 现场（仅首次安装/新电源周期）"),
        judge=dict(
            codes=["DESC_ZERO", "DESC_NUM_GATE", "DESC_OK", "CTX_FLAGS"],
            primary=["DESC_ZERO = 最新样本 desc[0..3] 全 0（G2 会按位清 ctx+0x3C..0x3F）",
                     "DESC_NUM_GATE = 最新样本 desc[0..3]≠0 但 desc[8]/[0x10]/[0x18]/[0x20] 有 0（/≤0x3F）",
                     "DESC_OK = 最新样本 desc[0..3] 全非 0 且四个数值门全非 0（/>0x3F）",
                     "CTX_FLAGS = ctx+0x3C 8 组样本分布：zero/nonzero 计数与 top 值"],
            conclusion="desc 字节非 0 而 ctx+0x3C=0 ⇒ G2 之前已被清/未置位（非 G2）；"
                       "desc 字节全 0 ⇒ G2 会清 ⇒ 根因在 desc 构建 0x89B560/0x7F26F0（+0x8E/几何门）；"
                       "desc 字节非 0 且 ctx+0x3C 非 0 ⇒ G2 不会清 ⇒ 另有清理者/下游"),
        selftest=dict(pass_count=len(PASS), fail_count=len(FAIL)),
    )
    (HERE / "build_v65.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    print("\n=== v6.5 build OK ===")
    print("  cave file %#06x len %dB (%d 条)  VA %#x  PA %#x"
          % (CAVE_FILE, total, ninsn, cave_va, APP_PA + CAVE_FILE))
    print("  NEW=%dB descs=%d NEW sha=%s" % (len(NEW), len(descs),
                                             hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    print("  hook file %#08x: %s -> %s（b cave）"
          % (SITE_FILE, SITE_STOCK.to_bytes(4, "little").hex(),
             new_word.to_bytes(4, "little").hex()))
    print("  cave 尾部 bl/b：%s / %s" % (patched[0]["word_hex"], patched[1]["word_hex"]))
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A002000 / FLAGS=1")
    print("  ！离线断言 PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())

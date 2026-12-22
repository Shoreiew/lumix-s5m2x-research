#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v64.py -- v6.4「fill 未触发层级判别」只读探针包构建（纯离线）

问题：本轮录制 fill 未触发，是
  L2（monitor 是否被调用 / request[8] 值）还是
  L3（monitor 内门 B file 0x89D458 `cbnz w1` 是否通过）？

4 个 hook（全部只读采样，不改业务语义；cave 尾重放原指令 + 跳回 site+4）：
  M  file 0x89C0E0  monitor 入口（mov x16,#0x1650）：计数 + x0(ctx) + ctx+0x30/0x3C 采样 → 洞 0x1A00 magic 0xDADA
  R1 file 0x89F9CC  `ldr w0,[x28,#8]`（request[8]）：计数 + x28 + u32[x28+8] + ring → 洞 0x1B00 magic 0xDBDB
  R2 file 0x89FD8C  `cmp w0,#0x64`：计数 + w0 + ring → 洞 0x1C00 magic 0xDCDC
  B  file 0x89D458  `cbnz w1`（门 B）：计数 + w1 + 通过次数 + x19/x20 + ctx+0x30/0x3C + ring → 洞 0x1D00 magic 0xDDDD

cave：file 0x2200..0x2400（stock 零区；4 段 464B，避开 v6.3 cave 0x1B80/0x2400、
v6.1 0x2600、v6.2 0x2E00）。1 cave desc + 4 hook desc = 5 desc ≤ 6；NEW=480B ≤ 0x400；
MB_FLAGS=1；窗1 洞 0x4_1A000000..0x4_1A002000。

地址：file = VA − 0x1_1CA36000；PA = VA + 0x3_00000000。
运行：.venv-mac/bin/python work/s9port/probe/v64/build_v64.py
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
APPLE_CAVE_FILE = 0x2200
CAVE_ZONE = (0x2200, 0x2400)     # 本包 cave 允许区间（stock 零区；v6.1=0x2600, v6.2=0x2E00, v6.3=0x1B80/0x2400）
CAVE_LIMIT = 0x200

# ---------------- 洞（PA 0x4_1A000000 内） ----------------
HOLE_VA = 0x1_1A000000
HOLE_PA = 0x4_1A000000
HOLES = {
    "M": dict(off=0x1A00, magic=0xDADA, name="monitor 入口 0x89C0E0"),
    "R1": dict(off=0x1B00, magic=0xDBDB, name="request[8] 装载 0x89F9CC"),
    "R2": dict(off=0x1C00, magic=0xDCDC, name="request[8] 比较 0x89FD8C"),
    "B": dict(off=0x1D00, magic=0xDDDD, name="门 B 0x89D458"),
}

# ---------------- 4 个站点 -----------------
SITES = {
    "M": dict(file=0x89C0E0, name="monitor_entry", stock=0xD282CA10,
              asm="mov x16,#0x1650", next_file=0x89C0E4,
              context=[(0x89C0E0, 0xD282CA10), (0x89C0E4, 0xCB3063FF),
                       (0x89C0E8, 0xA90353F3), (0x89C0EC, 0xA9045BF5)]),
    "R1": dict(file=0x89F9CC, name="req8_load", stock=0xB9400B80,
               asm="ldr w0,[x28,#8]", next_file=0x89F9D0,
               context=[(0x89F9C8, 0x94002252), (0x89F9CC, 0xB9400B80),
                        (0x89F9D0, 0x7101981F), (0x89F9D4, 0x54004440)]),
    "R2": dict(file=0x89FD8C, name="req8_cmp", stock=0x7101901F,
               asm="cmp w0,#0x64", next_file=0x89FD90,
               context=[(0x89FD84, 0x94001E6F), (0x89FD88, 0x17FFFF09),
                        (0x89FD8C, 0x7101901F), (0x89FD90, 0x54000A23)]),
    "B": dict(file=0x89D458, name="gate_B", stock=0x3500A321,
              asm="cbnz w1,0x89E8BC", next_file=0x89D45C,
              target_file=0x89E8BC,
              context=[(0x89D444, 0x384016C0), (0x89D448, 0x7100001F),
                       (0x89D44C, 0x1A800021), (0x89D450, 0xEB0202DF),
                       (0x89D454, 0x54FFFF81), (0x89D458, 0x3500A321),
                       (0x89D45C, 0x39410260)]),
}

# 每个 stub 的指令序列：普通汇编 / 局部标签 / ("FARB", target_file) 占位（构建期回填）

STUBS = [
    ("M", 0x2200, [
        "stp x9, x10, [sp, #-0x20]!",
        "stp x11, x12, [sp, #0x10]",
        "movz x9, #0x1a00",
        "movk x9, #0x1a00, lsl #16",
        "movk x9, #0x1, lsl #32",
        "movz w10, #0xdada",
        "ldr w11, [x9, #4]",
        "add w11, w11, #1",
        "stp w10, w11, [x9]",      # magic / count
        "str x0, [x9, #8]",            # x0 = ctx
        "cbz x0, Lmon_skip",
        "ldr w10, [x0, #0x30]",             # request[0]
        "ldr w12, [x0, #0x3c]",             # ctx+0x3C..0x3F (E1/G2 后 pas 标志)
        "stp w10, w12, [x9, #0x10]",
        "ldr w11, [x9, #4]",
        "and w11, w11, #7",
        "add x12, x9, #0x40",               # ring = 洞首+0x40
        "add x12, x12, w11, uxtw #2",
        "ldr w10, [x9, #0x14]",
        "str w10, [x12]",
        "Lmon_skip:",
        "dc civac, x9",
        "add x11, x9, #0x40",
        "dc civac, x11",
        "dsb ish",
        "ldp x11, x12, [sp, #0x10]",
        "ldp x9, x10, [sp], #0x20",
        "movz x16, #0x1650",                # 重放原指令
        ("FARB", "M"),                      # b site+4
    ]),
    ("R1", 0x2270, [
        "stp x9, x10, [sp, #-0x20]!",
        "stp x11, x12, [sp, #0x10]",
        "movz x9, #0x1b00",
        "movk x9, #0x1a00, lsl #16",
        "movk x9, #0x1, lsl #32",
        "movz w10, #0xdbdb",
        "ldr w11, [x9, #4]",
        "add w11, w11, #1",
        "stp w10, w11, [x9]",
        "str x28, [x9, #8]",
        "cbz x28, Lreq_skip",
        "ldr w10, [x28, #8]",               # u32[x28+8] = request[8]
        "str w10, [x9, #0x10]",
        "ldr w11, [x9, #4]",
        "and w11, w11, #15",
        "add x12, x9, #0x40",
        "add x12, x12, w11, uxtw #2",
        "str w10, [x12]",
        "Lreq_skip:",
        "dc civac, x9",
        "add x11, x9, #0x40",
        "dc civac, x11",
        "dsb ish",
        "ldp x11, x12, [sp, #0x10]",
        "ldp x9, x10, [sp], #0x20",
        "ldr w0, [x28, #8]",                # 重放原指令
        ("FARB", "R1"),
    ]),
    ("R2", 0x22D8, [
        "stp x9, x10, [sp, #-0x20]!",
        "stp x11, x12, [sp, #0x10]",
        "movz x9, #0x1c00",
        "movk x9, #0x1a00, lsl #16",
        "movk x9, #0x1, lsl #32",
        "movz w10, #0xdcdc",
        "ldr w11, [x9, #4]",
        "add w11, w11, #1",
        "stp w10, w11, [x9]",
        "str w0, [x9, #8]",
        "ldr w11, [x9, #4]",
        "and w11, w11, #15",
        "add x12, x9, #0x40",
        "add x12, x12, w11, uxtw #2",
        "str w0, [x12]",
        "dc civac, x9",
        "add x11, x9, #0x40",
        "dc civac, x11",
        "dsb ish",
        "ldp x11, x12, [sp, #0x10]",
        "ldp x9, x10, [sp], #0x20",
        "cmp w0, #0x64",                    # 重放原指令（最后一条，保住 NZCV）
        ("FARB", "R2"),
    ]),
    ("B", 0x2334, [
        "stp x9, x10, [sp, #-0x20]!",
        "stp x11, x12, [sp, #0x10]",
        "movz x9, #0x1d00",
        "movk x9, #0x1a00, lsl #16",
        "movk x9, #0x1, lsl #32",
        "movz w10, #0xdddd",
        "ldr w11, [x9, #4]",
        "add w11, w11, #1",
        "stp w10, w11, [x9]",
        "str w1, [x9, #8]",
        "str x19, [x9, #0x10]",
        "str x20, [x9, #0x18]",
        "cbz w1, Lgate_skip",
        "ldr w12, [x9, #0xc]",
        "add w12, w12, #1",
        "str w12, [x9, #0xc]",           # 门通过计数（w1 != 0）
        "Lgate_skip:",
        "lsr x10, x19, #32",                # 范围检查：x19 必须落在 0x1_00000000..0x1_FFFFFFFF
        "cmp x10, #1",
        "b.ne Lctx_skip",
        "ldr w10, [x19, #0x30]",
        "ldr w12, [x19, #0x3c]",
        "stp w10, w12, [x9, #0x20]",
        "ldr w11, [x9, #4]",
        "and w11, w11, #7",
        "add x12, x9, #0x40",
        "add x12, x12, w11, uxtw #3",
        "mov w10, w1",
        "ldr w11, [x9, #0x24]",
        "orr x10, x10, x11, lsl #32",       # ring 项 = (ctx3C<<32)|w1
        "str x10, [x12]",
        "Lctx_skip:",
        "dc civac, x9",
        "add x11, x9, #0x40",
        "dc civac, x11",
        "dsb ish",
        "ldp x11, x12, [sp, #0x10]",
        "ldp x9, x10, [sp], #0x20",
        "cbz w1, Lb_fall",                  # 重放原 cbnz 语义（远跳用 b 补齐）
        ("FARB", "B_target"),
        "Lb_fall:",
        ("FARB", "B"),
    ]),
]

# 洞布局（文档 + read_v64 解码用）
HOLE_LAYOUT = {
    "M": [("0x00", 4, "magic", 0xDADA), ("0x04", 4, "count", "monitor 调用次数"),
          ("0x08", 8, "ctx", "x0 = 捕获 ctx 指针"),
          ("0x10", 4, "ctx30", "ctx+0x30 = request[0]（进入 monitor 时）"),
          ("0x14", 4, "ctx3C", "ctx+0x3C..0x3F（E1/G2 后 pas 标志，进入 monitor 时）"),
          ("0x40", 32, "ctx3C_ring[8]", "最近 8 次 ctx3C（idx=count&7）")],
    "R1": [("0x00", 4, "magic", 0xDBDB), ("0x04", 4, "count", "request[8] 装载次数"),
           ("0x08", 8, "x28", "request 结构指针"),
           ("0x10", 4, "req8", "u32[x28+8] 最新值"),
           ("0x40", 64, "req8_ring[16]", "最近 16 个 request[8]（idx=count&15）")],
    "R2": [("0x00", 4, "magic", 0xDCDC), ("0x04", 4, "count", "cmp 执行次数（request[8]<0x66 路径）"),
           ("0x08", 4, "w0", "w0 最新值"),
           ("0x40", 64, "w0_ring[16]", "最近 16 个 w0（idx=count&15）")],
    "B": [("0x00", 4, "magic", 0xDDDD), ("0x04", 4, "count", "走到门 B 次数"),
          ("0x08", 4, "w1", "w1 最新值（=OR(ctx+0x3C..0x3F)）"),
          ("0x0C", 4, "pass_count", "w1 != 0 的次数（门 B 通过）"),
          ("0x10", 8, "x19", "ctx"),
          ("0x18", 8, "x20", "x20 指针"),
          ("0x20", 4, "ctx30", "ctx+0x30"),
          ("0x24", 4, "ctx3C", "ctx+0x3C..0x3F"),
          ("0x40", 64, "ring[8]", "最近 8 项 u64 = (ctx3C<<32)|w1（idx=count&7）")],
}

MAGIC_STOCK = {k: f"{v['magic']:04x}" for k, v in HOLES.items()}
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


def dec_b(pc, word):
    assert (word & 0xFC000000) == 0x14000000, hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


# ---------------------------------------------------------------- 汇编（clang 交叉；远跳占位回填）
def _elf_text(blob):
    """从 ELF64 relocatable 里取可执行 PROGBITS 段（.text）字节。"""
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
    """items: 字符串汇编行（含局部标签）/ ('FARB', tag) 占位。
    返回 (code bytes, [(instr_idx, tag)], insn_count)。标签不占字节。"""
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
    ck("镜像 sha256 == json 常量（75a4946f…）", sha == APP_SHA256, sha[:16])

    # ---- 1) 站点原字节/上下文（◆ 镜像断言）----
    for k, s in SITES.items():
        for f, w in s["context"]:
            got = struct.unpack_from("<I", img, f)[0]
            ck("站点上下文 %s file %#x == %#x（镜像）" % (k, f, w), got == w, hex(got))
        got = struct.unpack_from("<I", img, s["file"])[0]
        ck("%s 站点原字 == %#x" % (k, s["stock"]), got == s["stock"], hex(got))
        nxt = struct.unpack_from("<I", img, s["next_file"])[0]
        ck("%s next 原字非 0（site 后 1 条为真实指令）" % k, nxt != 0, hex(nxt))
    # B 站点 cbnz 目标 == fill 块 0x89E8BC
    bpc = APP_VA + SITES["B"]["file"]
    bw = SITES["B"]["stock"]
    imm19 = (bw >> 5) & 0x7FFFF
    if imm19 & 0x40000:
        imm19 -= 0x80000
    btgt = bpc + (imm19 << 2)
    ck("B 站点 cbnz 解码目标 == fill 块 file 0x89E8BC", btgt == APP_VA + 0x89E8BC, hex(btgt))

    # ---- 2) cave 落点 stock 全零 ----
    z0, z1 = CAVE_ZONE
    ck("cave 落点 file 0x2200..0x2400 stock 全零", not any(img[z0:z1]), "zone=%#x..%#x" % (z0, z1))
    ck("cave 落点 0x1B78..0x3168 大零区之内", z0 >= 0x1B78 and z1 <= 0x3168)

    # ---- 3) 汇编 4 段 cave + 远跳回填 ----
    cave = bytearray()
    stub_info = {}
    for k, off, items in STUBS:
        code, far, ninsn = assemble(items)
        va = APP_VA + off
        patched = []
        for idx, tag in far:
            pc = va + 4 * idx
            if tag in ("M", "R1", "R2"):
                tgt = APP_VA + SITES[tag]["next_file"]
            elif tag == "B":
                tgt = APP_VA + SITES["B"]["next_file"]
            elif tag == "B_target":
                tgt = APP_VA + SITES["B"]["target_file"]
            else:
                raise SystemExit("bad tag " + tag)
            word = enc_b(pc, tgt)
            struct.pack_into("<I", code, 4 * idx, word)
            patched.append(dict(pc=hex(pc), tag=tag, target=hex(tgt), word_hex=hex(word),
                                le=word.to_bytes(4, "little").hex()))
        stub_info[k] = dict(file=off, va=hex(va), insn=ninsn, len=len(code),
                            sha256=hashlib.sha256(code).hexdigest(),
                            far_b=patched, code=bytes(code))
        ck("cave[%s] 长度 = 4B×%d" % (k, ninsn), len(code) == 4 * ninsn)
        cave += code
    total = len(cave)
    ck("cave 总长 %dB <= 0x200" % total, total <= CAVE_LIMIT, str(total))
    ck("cave 尾部 %#x < 0x2400（不碰 v6.3 cave）" % (APPLE_CAVE_FILE + total),
       APPLE_CAVE_FILE + total <= 0x2400, hex(APPLE_CAVE_FILE + total))
    cave_va = APP_VA + APPLE_CAVE_FILE

    # 反汇编复核：远跳目标 / 栈帧 / dc/dsb / 无 adrp
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    for k, _, items in STUBS:
        code = stub_info[k]["code"]
        ninsn = stub_info[k]["insn"]
        va = APP_VA + stub_info[k]["file"]
        insns = list(md.disasm(code, va))
        ck("cave[%s] 反汇编 %d 条完整" % (k, ninsn),
           len(insns) == ninsn and all(i.size == 4 for i in insns), str(len(insns)))
        texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
        ck("cave[%s] 无 adrp（洞基址用 movz/movk 构造）" % k,
           not any(t.startswith("adrp") for t in texts))
        ck("cave[%s] dc civac ×2 + dsb ×1" % k,
           sum(t.startswith("dc civac") for t in texts) == 2
           and sum(t.startswith("dsb") for t in texts) == 1)
        ck("cave[%s] 栈帧 stp/ldp 成对（x9-x12 保存恢复）" % k,
           sum(t.startswith("stp") and "[sp" in t for t in texts) == 2
           and sum(t.startswith("ldp") and "[sp" in t for t in texts) == 2)
        # 尾 b
        tail_pc = va + 4 * (ninsn - 1)
        tail_w = struct.unpack_from("<I", code, 4 * (ninsn - 1))[0]
        if k == "B":
            exp = None
        else:
            exp = APP_VA + SITES[k]["next_file"]
        ck("cave[%s] 尾部最后一条 = b %s" % (k, hex(exp) if exp else "site+4/target"),
           (tail_w & 0xFC000000) == 0x14000000 and (exp is None or dec_b(tail_pc, tail_w) == exp),
           hex(tail_w))
        if k == "B":
            # 倒数第 2 条为 cbz（局部）或 b target：检查 b target 占位已回填
            w1 = struct.unpack_from("<I", code, 4 * (ninsn - 2))[0]
            ck("cave[B] 通过路径 b 目标 == fill 块 0x1_1D2D48BC",
               dec_b(va + 4 * (ninsn - 2), w1) == APP_VA + 0x89E8BC, hex(w1))

    # ---- 4) 4 个 hook 字 ----
    hooks = {}
    for k, s in SITES.items():
        site_va = APP_VA + s["file"]
        stub_va = APP_VA + stub_info[k]["file"]
        new = enc_b(site_va, stub_va)
        assert dec_b(site_va, new) == stub_va
        ck("hook[%s] stock %#x -> %s b（目标 cave %#x）" % (k, s["stock"], new.to_bytes(4, "little").hex(), stub_va),
           dec_b(site_va, new) == stub_va and abs(stub_va - site_va) < (1 << 27))
        hooks[k] = dict(name=s["name"], file=s["file"], site_va=hex(site_va), site_pa=hex(APP_PA + s["file"]),
                        orig_word=hex(s["stock"]), orig_le=s["stock"].to_bytes(4, "little").hex(),
                        orig_asm=s["asm"], new_word=hex(new), new_le=new.to_bytes(4, "little").hex(),
                        new_asm="b #%#x" % stub_va, target_va=hex(stub_va),
                        next_file=s["next_file"], next_va=hex(APP_VA + s["next_file"]),
                        next_word=hex(struct.unpack_from("<I", img, s["next_file"])[0]),
                        live_ok=[s["stock"].to_bytes(4, "little").hex(), new.to_bytes(4, "little").hex()],
                        context=[dict(file=hex(f), word=hex(w)) for f, w in s["context"]])
        if k == "B":
            hooks[k]["target_file"] = s["target_file"]
            hooks[k]["target_va"] = hex(APP_VA + s["target_file"])

    # ---- 5) 组包（5 desc）----
    descs = [dict(i=0, name="cave_v64", kind="cave_all", file=APPLE_CAVE_FILE,
                  va=hex(cave_va), pa=hex(APP_PA + APPLE_CAVE_FILE),
                  len=total, src_off=0, stock_zero=True,
                  note="4 段只读采样 cave（M/R1/R2/B），stock 零区 0x2200..0x2400")]
    off = total
    for k in ("M", "R1", "R2", "B"):
        descs.append(dict(i=len(descs), name="hook_" + k, kind="hook_" + k,
                          file=SITES[k]["file"], va=hex(APP_VA + SITES[k]["file"]),
                          pa=hex(APP_PA + SITES[k]["file"]), len=4, src_off=off,
                          stock_zero=False,
                          note="%s %s → b cave_v64[%s]" % (k, SITES[k]["asm"], k)))
        off += 4
    NEW = bytes(cave)
    for k in ("M", "R1", "R2", "B"):
        NEW += bytes.fromhex(hooks[k]["new_le"])
    DESC = b"".join(struct.pack("<QII", hx(d["pa"]), d["len"], d["src_off"]) for d in descs)
    ck("desc 数 = 5（1 cave + 4 hook，<=6）", len(descs) == 5, str(len(descs)))
    ck("NEW = %dB <= 0x400" % len(NEW), len(NEW) <= 0x400, str(len(NEW)))
    ck("desc src_off 连续覆盖 NEW",
       [d["src_off"] for d in descs] == [0, total, total + 4, total + 8, total + 12]
       and sum(d["len"] for d in descs) == len(NEW))
    ck("所有 dst PA = VA + 0x3_00000000 且在窗0 0x4_10000000..0x4_30000000",
       all(hx(d["pa"]) == hx(d["va"]) + 0x3_00000000
           and 0x4_10000000 <= hx(d["pa"]) < 0x4_30000000 for d in descs))
    ck("洞全部在窗1 0x4_1A000000..0x4_1A002000（4 个 magic 地址）",
       all(0x4_1A000000 <= HOLE_PA + h["off"] < 0x4_1A002000 for h in HOLES.values()))

    # ---- 6) 产物 ----
    (HERE / "cave_v64.bin").write_bytes(bytes(cave))
    (HERE / "payload_new.bin").write_bytes(NEW)
    (HERE / "payload_desc.bin").write_bytes(DESC)

    meta = dict(
        version="v6.4",
        name="fill 未触发层级判别只读探针（L2 monitor/request[8] vs L3 门 B）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin；未连相机/未碰 USB/未写任何固件或 NAND",
        question="本轮录制 fill 未触发：L2（monitor 未被调用 / request[8] 值不适配）还是 L3（门 B 0x89D458 未通过）？",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - 0x1_1CA36000；PA = VA + 0x3_00000000"),
        cave=dict(file=APPLE_CAVE_FILE, va=hex(cave_va), pa=hex(APP_PA + APPLE_CAVE_FILE),
                  len=total, limit=hex(CAVE_LIMIT), zone=[hex(z0), hex(z1)],
                  sha256=hashlib.sha256(cave).hexdigest(),
                  note="4 段 stub 共享一个 desc；各段入口见 stubs",
                  stubs={k: {kk: vv for kk, vv in v.items() if kk != "code"}
                         for k, v in stub_info.items()}),
        hooks=hooks,
        hole=dict(va=hex(HOLE_VA), pa=hex(HOLE_PA),
                  layout={k: dict(off=hex(v["off"]), magic=hex(v["magic"]), name=v["name"],
                                  fields=HOLE_LAYOUT[k]) for k, v in HOLES.items()}),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(0x4_1A000000), hex(0x4_1A002000)],
                   descs=[{kk: vv for kk, vv in d.items()} for d in descs],
                   desc_hex=DESC.hex(), new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v64.py：默认 EXP=live（cave 允许 stock 全零/本包；hook 允许 stock/本包）；"
                             "--min cave 假设全零、只读 4 个 hook 现场"),
        judge=dict(
            codes=["MONITOR_NOT_CALLED", "MONITOR_CALLED", "REQ8_VALUES",
                   "GATE_B_PASS_RATIO"],
            primary=["MONITOR_NOT_CALLED = 洞 0x1A00 magic=0xDADA 且 count==0（monitor 本轮 0 次调用）",
                     "MONITOR_CALLED = M count>0（monitor 被调用）",
                     "REQ8_VALUES = 0x1B00 req8_ring 的值分布（0x64/0x66/0x67/0x68 才是 monitor 分派阶段）",
                     "GATE_B_PASS_RATIO = 洞 0x1D00 pass_count / count（w1!=0 比例）"],
            conclusion="若 M=0 ⇒ L2（monitor 未被调用）；若 M>0 且 B=0 ⇒ 链未到门 B（monitor 内早退，L2 调用路径）；"
                       "若 B>0 且通过率=0 ⇒ L3（门 B 未通过，w1=0 即 ctx+0x3C..0x3F 全 0）；"
                       "若门 B 通过率>0 ⇒ 不在 L2/L3 门 B，看 fill 下游（L3 数据门/memcpy）"),
        selftest=dict(pass_count=len(PASS), fail_count=len(FAIL)),
    )
    (HERE / "build_v64.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    print("\n=== v6.4 build OK ===")
    print("  cave file %#06x len %dB  4 段: %s" % (APPLE_CAVE_FILE, total,
          " / ".join("%s@%#x(%dB)" % (k, v["file"], v["len"]) for k, v in stub_info.items())))
    print("  NEW=%dB descs=%d NEW sha=%s" % (len(NEW), len(descs),
                                             hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    for k in ("M", "R1", "R2", "B"):
        print("  hook_%s file %#08x: %s -> %s" % (k, SITES[k]["file"],
              hooks[k]["orig_le"], hooks[k]["new_le"]))
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A002000 / FLAGS=1")
    print("  ！离线断言 PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())

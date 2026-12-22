#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v66.py -- v6.6「60p 录制 drive 描述符指针现场采样」只读探针包构建（纯离线）

目标（lead 2026-12-10 指定，承接 deep_g2_desc_source.md）：
  抓 60p 录制运行期 G2 desc 构建（0x89B560 → 0x7F26F0）实际拿到的 **drive 描述符指针**，
  判定它是不是我们修改的 SDM10（VA 0x1_1EAF9F60 / PA 0x4_1EAF9F60 / file 0x20C3F60），
  并把 G2 两道门的输入字节（+0x8E / +0xA2 / +0xB0 / +0x8A..+0x8D）当场打包 ⇒ 离线判「缺哪些字节」。

1 hook（**只读采样，不改业务语义**）：
  H  file 0x9782C0  __drive_desc_copy 存根首条 = `b 0x983630`（word 0x14002CDC）
     ▸ 0x89B744 `bl 0x9782C0`（x0=[ctx+0x1B0]=drive 描述符指针, x1=sp+0x7C 输出 5 字节）
     → 4B 替换 `b cave`；cave 采样后**重放原指令** `b 0x983630`（尾调用语义，
       x30 仍是调用者 bl 的返回地址 0x89B748，0x983630 的 ret 正常回 0x89B748）。
     ▸ 该存根有 6 个 bl 调用点（镜像 xref：0x34D88C/0x7F1BB0/0x896E4C/0x89B744/0x8AF4C8/0x981524）
       ⇒ cave 同时采 x30(LR)：LR==0x89B748 的样本 = **G2 desc 构建链**（其余 caller 可区分）。
     ▸ 站点头是 b（尾调用），0x9782C4..0x9782CC 是 3 条 udf（镜像断言，非指令流）
       ⇒ "重放原指令"即恢复控制流，无独立 fall-through "b next"（在 json/README 写清）。
     ▸ 栈帧/寄存器：只碰 x9-x14（caller-saved）并在重放前恢复 + NZCV 保存恢复；x0/x1/x30 原样。

cave 采样（洞 PA 0x4_1A000000，0x2000 窗口）：
  基址 VA 0x1_1A001E80（洞偏移 0x1E80；**非 lead 建议的 0x1F80 区**——0x1F80..0x2000 仅 0x80B，
  放不下 8 组 ×(x0,x1,LR)+几何+分类（需 0x130B），故前推到 0x1E80，见 json.hole.layout_note）
  0x1E80 magic=0xDFDF / 0x1E84 count++ / 0x1E88 idx=count&7（先写 magic+count → dc civac+dsb → 再 deref）
  0x1E90+idx*8 = x0（drive 描述符指针）      0x1ED0+idx*8 = x1（输出缓冲 sp+0x7C）
  0x1F10+idx*8 = x30(LR=调用点+4)             0x1F50+idx*8 = 几何 8B：
      lo u32 = [+8E | +8A<<8 | +8B<<16 | +8C<<24]，hi u32 = [+8D | +A2<<8 | +B0<<16 | +A0<<24]
      （+0xA0 为超出 lead 清单的额外 1B：区分「5B 最小补丁」vs「192B canonical 整块」，
        h1v3 canonical +0xA0=0x0F、stock=0x00）
  0x1F90+idx*4 = class（1 = x0==SDM10 VA；2 = x0 落在 SDM 描述符页 0x1_1EAF0000..0x1_EAFFFF；0 = 其它）
  范围检查：x0 高 4bit==0x11 才 deref（对 x1/x30 只记录不 deref）。

cave 落点：file 0x2080..0x2200（lead 建议 0x2080 起；本 cave ~0x140B ≤ 0x180B 上限，
结束 < 0x2200，不碰 v6.4 cave 0x2200..；与 v6.5 cave 0x2100..0x2200 部分重叠——仅
「同 boot 残留旧包」时发生，stage 门禁会 abort（零写入），已注明）。
2 desc = 1 cave + 1 hook；NEW ≤ 0x400；FLAGS=1；窗1 洞 0x4_1A000000..0x4_1A002000。

地址：file = VA − 0x1_1CA36000；PA = VA + 0x3_00000000。
运行：.venv-mac/bin/python work/s9port/probe/v66/build_v66.py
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
M7 = ROOT / "work" / "mode7" / "m7_payload.bin"

APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

# ---- cave ----
CAVE_FILE = 0x2080
CAVE_LIMIT = 0x180                       # 0x2080..0x2200（不碰 v6.4 cave 0x2200..）
CAVE_ZONE = (0x2080, 0x2200)
BIG_ZERO = (0x1B78, 0x3168)              # stock 大零区（v6.4/v6.5 已断言）

# ---- 站点：file 0x9782C0 = `b 0x983630`（drive desc 5 字节拷贝存根） ----
SITE_FILE = 0x9782C0
SITE_VA = APP_VA + SITE_FILE             # 0x1_1D3AE2C0
SITE_STOCK = 0x14002CDC                  # b #0x1d3b9630（LE dc2c0014）
COPY_FILE = 0x983630
COPY_VA = APP_VA + COPY_FILE             # 0x1_1D3B9630（被尾调用的真实函数体）
COPY_HEAD = 0xF100001F                   # cmp x0,#0（0x983630 首条，镜像断言）
CALLER_SITE_FILE = 0x89B744              # G2 desc 构建链调用点（bl 0x9782C0）
CALLER_RET = APP_VA + 0x89B748           # = 0x1_1D2D1748（G2 链样本的 x30/LR）
STUB_TAIL = [(0x9782C4, 0), (0x9782C8, 0), (0x9782CC, 0)]   # 存根 b 后 3 条 udf

# ---- SDM 描述符表（file 0x20C4320，24 项 ×0x10 = {u32 id,u32 0,u64 descVA}） ----
SDM_TBL_FILE = 0x20C4320
SDM_TBL_VA = APP_VA + SDM_TBL_FILE       # 0x1_1EAFA320
SDM10_FILE = 0x20C3F60
SDM10_VA = APP_VA + SDM10_FILE           # 0x1_1EAF9F60
SDM10_PA = APP_PA + SDM10_FILE           # 0x4_1EAF9F60（lead 指定判据）
SDM_PAGE_LO = 0x1_1EAF0000
SDM_PAGE_HI = 0x1_1EB00000               # 24 项 descVA 全落此 64 KiB 页（◇ 直读验证）
SDM10_STOCK = dict(f8a=0x00, f8b=0x00, f8c=0x00, f8d=0x00, f8e=0x00, a2=0x0000, b0=0x0000, a0=0x00)
SDM10_H1V3 = dict(f8a=0x01, f8b=0x00, f8c=0x00, f8d=0x01, f8e=0x01, a2=0x0008, b0=0x000D, a0=0x0F)

# ---- 洞 ----
HOLE_VA = 0x1_1A000000
HOLE_PA = 0x4_1A000000
HOLE = dict(off=0x1E80, magic=0xDFDF, name="drive 描述符指针 0x9782C0 入口（x0=desc,x1=out）")
L = dict(magic=0x000, count=0x004, idx=0x008,
         x0_ring=0x010, x1_ring=0x050, lr_ring=0x090, geom_ring=0x0D0, class_ring=0x110)
HOLE_LEN = 0x130                          # 0x1E80..0x1FB0
HOLE_WRITE_MAX = HOLE_PA + HOLE["off"] + L["class_ring"] + 7 * 4 + 4

# ======================================================================
# cave 汇编（重放尾调用 = FARB "COPY"）
# ======================================================================
STUB = [
    # 栈帧：x9-x14 + NZCV（x0/x1/x30 原样不变）
    "stp x9, x10, [sp, #-0x30]!",
    "stp x11, x12, [sp, #0x10]",
    "stp x13, x14, [sp, #0x20]",
    "mrs x16, nzcv",
    # x9 = 洞基址 VA 0x1_1A001E80
    "movz x9, #0x1e80",
    "movk x9, #0x1a00, lsl #16",
    "movk x9, #0x1, lsl #32",
    # magic + count++（先落盘）
    "ldr w10, [x9, #4]",
    "add w10, w10, #1",
    "movz w11, #0xdfdf",
    "stp w11, w10, [x9]",
    # idx = count & 7
    "and w12, w10, #7",
    "str w12, [x9, #8]",
    # deref 前先 flush magic/count/idx 所在行
    "dc civac, x9",
    "dsb ish",
    # x0 / x1 / x30 ring
    "add x13, x9, #0x10",
    "add x13, x13, w12, uxtw #3",
    "str x0, [x13]",
    "add x13, x9, #0x50",
    "add x13, x13, w12, uxtw #3",
    "str x1, [x13]",
    "add x13, x9, #0x90",
    "add x13, x13, w12, uxtw #3",
    "str x30, [x13]",
    # 范围检查：x0 高 4bit == 0x11 才 deref（否则 geom=0/class=0）
    "mov w11, #0",
    "mov w14, #0",
    "lsr x13, x0, #28",
    "cmp x13, #0x11",
    "b.ne Lskip",
    # 几何打包 lo = +8E | +8A<<8 | +8B<<16 | +8C<<24
    "ldrb w11, [x0, #0x8e]",
    "ldrb w13, [x0, #0x8a]",
    "orr w11, w11, w13, lsl #8",
    "ldrb w13, [x0, #0x8b]",
    "orr w11, w11, w13, lsl #16",
    "ldrb w13, [x0, #0x8c]",
    "orr w11, w11, w13, lsl #24",
    # 几何打包 hi = +8D | +A2<<8 | +B0<<16 | +A0<<24（+A0 额外 1B，见 docstring）
    "ldrb w14, [x0, #0x8d]",
    "ldrb w13, [x0, #0xa2]",
    "orr w14, w14, w13, lsl #8",
    "ldrb w13, [x0, #0xb0]",
    "orr w14, w14, w13, lsl #16",
    "ldrb w13, [x0, #0xa0]",
    "orr w14, w14, w13, lsl #24",
    "add x13, x9, #0xd0",
    "add x13, x13, w12, uxtw #3",
    "stp w11, w14, [x13]",
    # class：1 = x0==SDM10 VA；2 = x0 落 SDM 描述符页；0 = 其它
    "movz x11, #0x9f60",
    "movk x11, #0x1eaf, lsl #16",
    "movk x11, #0x1, lsl #32",
    "cmp x0, x11",
    "cset w11, eq",
    "lsr x13, x0, #16",
    "movz x14, #0x1eaf",
    "movk x14, #0x1, lsl #16",
    "cmp x13, x14",
    "cset w13, eq",
    "lsl w13, w13, #1",
    "cmp w11, #1",
    "csel w11, w11, w13, eq",
    "Lskip:",
    "add x13, x9, #0x110",
    "add x13, x13, w12, uxtw #2",
    "str w11, [x13]",
    # 终 flush：写面 0x1E80..0x1FB0 共 5 条 cache line
    "dc civac, x9",
    "add x13, x9, #0x40", "dc civac, x13",
    "add x13, x13, #0x40", "dc civac, x13",
    "add x13, x13, #0x40", "dc civac, x13",
    "add x13, x13, #0x40", "dc civac, x13",
    "dsb ish",
    # 恢复 NZCV / x9-x14 / SP
    "msr nzcv, x16",
    "ldp x13, x14, [sp, #0x20]",
    "ldp x11, x12, [sp, #0x10]",
    "ldp x9, x10, [sp], #0x30",
    # 重放原指令 = 尾调用 0x983630（x30 原样 ⇒ 返回 0x89B748；无 fall-through）
    ("FARB", "COPY"),
]

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    detail = "" if detail == "" else str(detail)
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


def read_sdm_table(img):
    rows = []
    for i in range(24):
        id_, zero, va = struct.unpack_from("<IIQ", img, SDM_TBL_FILE + i * 0x10)
        f = va - APP_VA
        d = img[f:f + 192]
        rows.append(dict(slot=i, id=id_, va=hex(va), pa=hex(va + 0x3_00000000),
                         file=hex(f), f8a=d[0x8A], f8b=d[0x8B], f8c=d[0x8C], f8d=d[0x8D],
                         f8e=d[0x8E], a2=struct.unpack_from("<H", d, 0xA2)[0],
                         b0=struct.unpack_from("<H", d, 0xB0)[0], a0=d[0xA0],
                         desc_va_ok=(SDM_PAGE_LO <= va < SDM_PAGE_HI)))
    return rows


def main():
    img = APP.read_bytes()
    ck("镜像大小 = 36,160,000B", len(img) == APP_SIZE, str(len(img)))
    sha = hashlib.sha256(img).hexdigest()
    ck("镜像 sha256 == 常量（75a4946f…）", sha == APP_SHA256, sha[:16])

    # ---- 1) 站点/存根/上下文/被尾调用函数（◆ 镜像断言）----
    site_w = struct.unpack_from("<I", img, SITE_FILE)[0]
    ck("站点原字 file 0x9782C0 == 0x%08X（b 0x983630，LE %s）"
       % (SITE_STOCK, SITE_STOCK.to_bytes(4, "little").hex()), site_w == SITE_STOCK, hex(site_w))
    ck("站点 b 解码目标 == 0x983630（VA 0x%X）" % COPY_VA, dec_b(SITE_VA, site_w) == COPY_VA,
       hex(dec_b(SITE_VA, site_w)))
    ck("站点头是 b（尾调用；bits31:26==0x05）", (site_w & 0xFC000000) == 0x14000000)
    ck("站点后 3 条 = udf（0x9782C4..0x9782CC 非指令流，镜像断言）",
       all(struct.unpack_from("<I", img, f)[0] == 0 for f, _ in STUB_TAIL),
       [hex(struct.unpack_from("<I", img, f)[0]) for f, _ in STUB_TAIL])
    ck("被尾调用函数 0x983630 首条 = cmp x0,#0（0x%08X）" % COPY_HEAD,
       struct.unpack_from("<I", img, COPY_FILE)[0] == COPY_HEAD)
    ck("0x983630 内 +0x8A..+0x8E 五个 ldrb（拷贝源）就在其体内 0x98363C..0x98365C",
       all((struct.unpack_from("<I", img, 0x98363C + 4 * k)[0] & 0xFFC00000) == 0x39400000
           for k in range(0, 5, 2)), "ldrb [x0,#imm]")
    ck("G2 链调用点 file 0x89B744 原字 = bl 0x9782C0 的编码",
       dec_b(APP_VA + CALLER_SITE_FILE, struct.unpack_from("<I", img, CALLER_SITE_FILE)[0]) == SITE_VA,
       hex(struct.unpack_from("<I", img, CALLER_SITE_FILE)[0]))
    ck("G2 链 LR 常量 = 0x89B748（caller bl 的返回地址）",
       CALLER_RET == APP_VA + 0x89B748)

    # ---- 2) 存根 xref（镜像扫描）：6 个 bl 调用点 ⇒ x30 可区分 G2 链 ----
    xref = []
    for f in range(0, len(img) - 4, 4):
        w = struct.unpack_from("<I", img, f)[0]
        if (w & 0xFC000000) == 0x94000000 and dec_b(APP_VA + f, w) == SITE_VA:
            xref.append(f)
    ck("镜像 xref 到 0x9782C0 的 bl = 6 处（含 0x89B744 G2 链）", len(xref) == 6,
       [hex(x) for x in xref])
    ck("G2 链调用点 0x89B744 在 xref 内", CALLER_SITE_FILE in xref)

    # ---- 3) SDM 表 / SDM10 字段（◆ 直读）----
    tbl = read_sdm_table(img)
    ck("SDM 表 24 项全部 descVA 落 0x1_1EAF0000..0x1_EB0000 页",
       all(r["desc_va_ok"] for r in tbl), str([r["slot"] for r in tbl if not r["desc_va_ok"]]))
    ck("SDM10 = 表 slot10 / id10 / VA 0x%X / file %#x" % (SDM10_VA, SDM10_FILE),
       tbl[10]["va"] == hex(SDM10_VA) and tbl[10]["id"] == 10 and tbl[10]["file"] == hex(SDM10_FILE))
    ck("SDM10 PA == 0x%X（lead 判据 PA）" % SDM10_PA, SDM10_PA == 0x4_1EAF9F60)
    sd = img[SDM10_FILE:SDM10_FILE + 192]
    ck("SDM10 stock +8E=0 / +A2=0 / +B0=0（◆ 镜像）",
       sd[0x8E] == 0 and struct.unpack_from("<H", sd, 0xA2)[0] == 0
       and struct.unpack_from("<H", sd, 0xB0)[0] == 0,
       "8A..8E=%s A2=%d B0=%d" % (sd[0x8A:0x8F].hex(),
                                   struct.unpack_from("<H", sd, 0xA2)[0],
                                   struct.unpack_from("<H", sd, 0xB0)[0]))
    m7 = M7.read_bytes()
    ck("h1v3 canonical m7_payload[0:192] 字段 = 8E=1/A2=8/B0=13/8A..8D=01000001/9E=00/A0=0f（◆）",
       m7[0x8E] == 1 and struct.unpack_from("<H", m7, 0xA2)[0] == 8
       and struct.unpack_from("<H", m7, 0xB0)[0] == 13
       and m7[0x8A:0x8E].hex() == "01000001" and m7[0xA0] == 0x0F,
       "8A..8E=%s A2=%d B0=%d A0=%02x" % (m7[0x8A:0x8F].hex(),
                                           struct.unpack_from("<H", m7, 0xA2)[0],
                                           struct.unpack_from("<H", m7, 0xB0)[0], m7[0xA0]))
    h1 = dict(f8a=m7[0x8A], f8b=m7[0x8B], f8c=m7[0x8C], f8d=m7[0x8D], f8e=m7[0x8E],
              a2=struct.unpack_from("<H", m7, 0xA2)[0],
              b0=struct.unpack_from("<H", m7, 0xB0)[0], a0=m7[0xA0])
    ck("canonical 字段常量与代码内 SDM10_H1V3 一致", h1 == SDM10_H1V3, str(h1))

    # ---- 4) cave 落点 stock 全零 ----
    z0, z1 = CAVE_ZONE
    ck("cave 落点 file %#x..%#x stock 全零" % (z0, z1), not any(img[z0:z1]),
       "zone=%#x..%#x" % (z0, z1))
    ck("cave 落点在 stock 大零区 0x1B78..0x3168 内",
       z0 >= BIG_ZERO[0] and z1 <= BIG_ZERO[1])

    # ---- 5) 汇编 cave + 尾分支回填 ----
    code, far, ninsn = assemble(STUB)
    cave = bytearray(code)
    cave_va = APP_VA + CAVE_FILE
    patched = []
    for idx, tag in far:
        pc = cave_va + 4 * idx
        if tag != "COPY":
            raise SystemExit("bad tag " + tag)
        word = enc_b(pc, COPY_VA)
        struct.pack_into("<I", cave, 4 * idx, word)
        patched.append(dict(idx=idx, pc=hex(pc), tag=tag, target=hex(COPY_VA),
                            word_hex=hex(word), le=word.to_bytes(4, "little").hex()))
    total = len(cave)
    ck("cave = %d 条 / %dB ≤ limit %#x（file %#x..%#x）"
       % (ninsn, total, CAVE_LIMIT, CAVE_FILE, CAVE_FILE + total),
       total <= CAVE_LIMIT, str(total))
    ck("cave 尾部重放 b 0x983630（尾调用，无独立 b next）",
       len(patched) == 1 and word == enc_b(cave_va + 4 * (ninsn - 1), COPY_VA)
       and dec_b(hx(patched[0]["pc"]), struct.unpack_from("<I", cave, 4 * (ninsn - 1))[0]) == COPY_VA)
    WRITE_MNE = {"mov", "movz", "movk", "add", "sub", "and", "orr", "eor", "lsr", "lsl",
                 "asr", "ldr", "ldrb", "ldrh", "csel", "cset", "mrs", "sxtw", "uxtw", "ins"}

    def dest_of(ln):
        parts = ln.replace(",", " ").split()
        return parts[1] if len(parts) > 1 and parts[0] in WRITE_MNE else ""

    ck("cave 无 x30 写入（必须保持 caller bl 的 LR=0x89B748）",
       all(dest_of(ln) not in ("x30", "w30") for ln in STUB if isinstance(ln, str)))
    ck("cave 不写 x0/x1（输入原样交给 0x983630）",
       all(dest_of(ln) not in ("x0", "x1", "w0", "w1") for ln in STUB if isinstance(ln, str)))
    ck("cave 只把 x0/x1/x30 存进洞 ring（str，不改寄存器）",
       sum(1 for ln in STUB if isinstance(ln, str) and (ln.startswith("str x0")
           or ln.startswith("str x1") or ln.startswith("str x30"))) == 3)

    # ---- 6) 反汇编复核 ----
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    insns = list(md.disasm(bytes(cave), cave_va))
    ck("cave 反汇编 %d 条完整（4B×%d）" % (ninsn, ninsn),
       len(insns) == ninsn and all(i.size == 4 for i in insns), str(len(insns)))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    ck("cave 无 adrp/adr（洞基址用 movz/movk）",
       not any(t.startswith("adrp") or t.startswith("adr ") for t in texts))
    ck("dc civac ×6（早 1 + 终 5）+ dsb ×2",
       sum(t.startswith("dc civac") for t in texts) == 6
       and sum(t.startswith("dsb") for t in texts) == 2)
    ck("NZCV 保存/恢复成对（mrs nzcv + msr nzcv）",
       any(t.startswith("mrs") and "nzcv" in t for t in texts)
       and any(t.startswith("msr") and "nzcv" in t for t in texts))
    ck("栈帧 stp/ldp 成对（x9-x14 压 3 对、弹 3 对）",
       sum(t.startswith("stp") and "[sp" in t for t in texts) == 3
       and sum(t.startswith("ldp") and "[sp" in t for t in texts) == 3)
    ck("范围检查（lsr x0,#28 + cmp #0x11 + b.ne）",
       sum(t.startswith("lsr") and "#0x1c" in t for t in texts) == 1
       and sum(t.startswith("cmp") and "#0x11" in t for t in texts) == 1
       and sum(t.startswith("b.ne") for t in texts) == 1)
    ck("SDM10 判等常量 0x1_1EAF9F60 构造 = movz/movk/movk",
       sum(t.startswith(("mov ", "movz", "movk")) and "x11" in t for t in texts) >= 3
       and sum(t.startswith("movk") and "0x1eaf" in t for t in texts) == 1)
    ck("分类常量 0x1_1EAF 构造存在（窗口判据）",
       sum(1 for t in texts if "0x1eaf" in t) >= 2,
       [t for t in texts if "0x1eaf" in t])
    ck("最后一条 = b 0x983630（重放）",
       insns[-1].mnemonic.startswith("b") and insns[-1].op_str.startswith("#"))

    # ---- 7) 组包（2 desc）----
    descs = [
        dict(i=0, name="cave_v66", kind="cave_all", file=CAVE_FILE,
             va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE), len=total, src_off=0,
             stock_zero=True,
             note="drive 描述符指针采样 cave（%d 条，stock 零区 0x2080..0x2200 内，结束 %#x）"
                  % (ninsn, CAVE_FILE + total)),
        dict(i=1, name="hook_H", kind="hook_H", file=SITE_FILE,
             va=hex(SITE_VA), pa=hex(APP_PA + SITE_FILE), len=4, src_off=total,
             stock_zero=False,
             note="0x9782C0 b 0x983630（drive desc 拷贝存根）→ b cave_v66"),
    ]
    NEW = bytes(cave) + enc_b(SITE_VA, cave_va).to_bytes(4, "little")
    DESC = b"".join(struct.pack("<QII", hx(d["pa"]), d["len"], d["src_off"]) for d in descs)
    ck("desc 数 = 2（1 cave + 1 hook）", len(descs) == 2, str(len(descs)))
    ck("NEW = %dB ≤ 0x400" % len(NEW), len(NEW) <= 0x400, str(len(NEW)))
    ck("desc src_off 连续覆盖 NEW",
       [d["src_off"] for d in descs] == [0, total] and sum(d["len"] for d in descs) == len(NEW))
    ck("所有 dst PA = VA + 0x3_00000000 且在窗0 0x4_10000000..0x4_30000000",
       all(hx(d["pa"]) == hx(d["va"]) + 0x3_00000000
           and 0x4_10000000 <= hx(d["pa"]) < 0x4_30000000 for d in descs))
    ck("洞所有写点在窗1 0x4_1A000000..0x4_1A002000",
       0x4_1A000000 <= HOLE_PA + HOLE["off"] + L["magic"]
       and HOLE_WRITE_MAX <= 0x4_1A002000, "max_pa=%#x" % HOLE_WRITE_MAX)
    ck("cave 尾部 = %#x < 0x2200（不碰 v6.4 cave 0x2200..）",
       CAVE_FILE + total < 0x2200, hex(CAVE_FILE + total))
    new_word = enc_b(SITE_VA, cave_va)
    ck("hook stock 0x%08X → b cave（%s，目标 0x%X）"
       % (SITE_STOCK, new_word.to_bytes(4, "little").hex(), cave_va),
       dec_b(SITE_VA, new_word) == cave_va)
    ck("hook b 距离在 ±128MB 内", abs(cave_va - SITE_VA) < (1 << 27))

    # ---- 8) 产物 ----
    (HERE / "cave_v66.bin").write_bytes(bytes(cave))
    (HERE / "payload_new.bin").write_bytes(NEW)
    (HERE / "payload_desc.bin").write_bytes(DESC)

    meta = dict(
        version="v6.6",
        name="60p 录制 drive 描述符指针现场采样只读探针（SDM10 判定 + G2 门输入字节）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin 与 work/mode7/m7_payload.bin；"
             "未连相机/未碰 USB/未写任何固件或 NAND",
        question="60p 录制时 0x89B560 desc 构建链上 [ctx+0x1B0]→0x9782C0 实际拿到的是不是 SDM10"
                 "（VA 0x1_1EAF9F60 / PA 0x4_1EAF9F60）？它此刻的 +0x8E/+0xA2/+0xB0/+0x8A..+0x8D"
                 "（G2 desc[0..3] 与两道几何门的全部输入）是什么？缺哪些字节？",
        chain="0x89C0E0 monitor → 0x89C438 bl G2 0x89B050（G2 清 ctx+0x3C..）; "
              "desc 构建 0x89B560 @0x89B73C x25=[ctx+0x1B0] → 0x89B744 bl 0x9782C0"
              "（存根 b 0x983630：desc+0x8A..+0x8E → sp+0x7C..0x80）→ 0x7F26F0 判 +0x8E/几何门",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - 0x1_1CA36000；PA = VA + 0x3_00000000"),
        site=dict(kind="thunk_0x9782C0", file=hex(SITE_FILE), va=hex(SITE_VA),
                  pa=hex(APP_PA + SITE_FILE),
                  stock_word=hex(SITE_STOCK), stock_le=SITE_STOCK.to_bytes(4, "little").hex(),
                  stock_asm="b 0x983630（尾调用的 drive desc 5B 拷贝存根）",
                  tail_udf=[hex(f) for f, _ in STUB_TAIL],
                  next_semantic=dict(file=hex(COPY_FILE), va=hex(COPY_VA),
                                     note="原指令 `b` 的目标 = 语义 next（无 fall-through）"),
                  new_word=hex(new_word), new_le=new_word.to_bytes(4, "little").hex(),
                  target_va=hex(cave_va),
                  live_ok=[SITE_STOCK.to_bytes(4, "little").hex(),
                           new_word.to_bytes(4, "little").hex()],
                  copy=dict(file=hex(COPY_FILE), va=hex(COPY_VA), head_word=hex(COPY_HEAD),
                            head_asm="cmp x0,#0",
                            field_offsets=dict(f8a=hex(0x8A), f8b=hex(0x8B), f8c=hex(0x8C),
                                               f8d=hex(0x8D), f8e=hex(0x8E)),
                            impl="0x983630 是 c-ABI 函数；0x9782C0 是 `b` 尾调用存根"),
                  g2_chain_caller=dict(site_file=hex(CALLER_SITE_FILE), ret_va=hex(CALLER_RET),
                                       note="x30==0x1_1D2D1748 的样本 = G2 desc 构建链"),
                  xref_bl=[hex(x) for x in xref],
                  xref_note="x30(LR) = 调用点+4；6 个调用点 ⇒ 用 LR 过滤 G2 链样本"),
        cave=dict(file=CAVE_FILE, va=hex(cave_va), pa=hex(APP_PA + CAVE_FILE),
                  len=total, limit=hex(CAVE_LIMIT), zone=[hex(z0), hex(z1)],
                  sha256=hashlib.sha256(cave).hexdigest(), insn=ninsn, far_b=patched,
                  replay_note="站点头是 b（尾调用）⇒ cave 尾部重放 `b 0x983630` 即恢复控制流；"
                              "0x9782C4 起 3 条 udf 证明无 fall-through",
                  regs_note="只碰 x9-x14（caller-saved），重放前全部恢复；NZCV 保存/恢复；"
                            "x0/x1/x30 原样（x30 不被写 ⇒ 0x983630 返回 0x89B748）",
                  clobber_list=["x9", "x10", "x11", "x12", "x13", "x14", "x16", "nzcv"],
                  probe_location_note="lead 建议 cave 0x2080..0x2100（0x80B=32 条）放不下本采样"
                                      "（%d 条/%dB）；故仍从 0x2080 起、上限 0x180B（结束 %#x < 0x2200）。"
                                      "与 v6.5 cave 0x2100..0x2200 部分重叠 → 仅同 boot 残留旧包时冲突，"
                                      "stage_v66.py 门禁会 abort（零写入）"
                                      % (ninsn, total, CAVE_FILE + total)),
        hole=dict(va=hex(HOLE_VA), pa=hex(HOLE_PA),
                  off=hex(HOLE["off"]), magic=hex(HOLE["magic"]), name=HOLE["name"],
                  len=hex(HOLE_LEN), write_max_pa=hex(HOLE_WRITE_MAX),
                  layout_note="lead 建议的 0x1F80(x0)/0x1FC0(x1) 区只有 0x80B（16 qword），"
                              "放不下 8 组 ×(x0,x1,LR)+几何+分类（本布局需 0x130B）⇒ 前推到 0x1E80；"
                              "全在洞窗 0x4_1A000000..0x4_1A002000 内（写面 0x1E80..0x1FB0）",
                  layout=[
                      dict(off="0x1E80", size=4, name="magic", value=hex(HOLE["magic"])),
                      dict(off="0x1E84", size=4, name="count", note="0x9782C0 入口执行次数（先 ++ 再取 idx）"),
                      dict(off="0x1E88", size=4, name="idx", note="count & 7"),
                      dict(off="0x1E90+idx*8", size=8, name="x0",
                           note="drive 描述符指针（[ctx+0x1B0]）"),
                      dict(off="0x1ED0+idx*8", size=8, name="x1", note="输出缓冲（G2 链 = sp+0x7C）"),
                      dict(off="0x1F10+idx*8", size=8, name="x30_lr",
                           note="LR=调用点+4；0x1_1D2D1748 = G2 desc 构建链"),
                      dict(off="0x1F50+idx*8", size=4, name="geom_lo",
                           note="+8E | +8A<<8 | +8B<<16 | +8C<<24（u32）"),
                      dict(off="0x1F54+idx*8", size=4, name="geom_hi",
                           note="+8D | +A2<<8 | +B0<<16 | +A0<<24（u32；A2/B0 取低字节）"),
                      dict(off="0x1F90+idx*4", size=4, name="class",
                           note="1=x0==SDM10 VA；2=x0 落 0x1_1EAF0000..0x1_EB0000 页；0=其它"),
                  ]),
        sdm=dict(table_file=hex(SDM_TBL_FILE), table_va=hex(SDM_TBL_VA),
                 page=[hex(SDM_PAGE_LO), hex(SDM_PAGE_HI)],
                 sdm10=dict(slot=10, id=10, file=hex(SDM10_FILE), va=hex(SDM10_VA),
                            pa=hex(SDM10_PA),
                            patched_file_offsets=dict(f8e=hex(SDM10_FILE + 0x8E),
                                                      a2=hex(SDM10_FILE + 0xA2),
                                                      b0=hex(SDM10_FILE + 0xB0))),
                 entries=tbl,
                 stock=SDM10_STOCK, h1v3=SDM10_H1V3,
                 h1v3_source="work/mode7/m7_payload.bin[0:192]",
                 minimal_patch_note="G2 判据最小数据补丁（deep_g2_desc_source §六 P2）："
                                    "file 0x20C3FEE 00→01（+8E）、0x20C4002 00 00→08 00（+A2）、"
                                    "0x20C4010 00 00→0D 00（+B0）"),
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(0x4_1A000000), hex(0x4_1A002000)],
                   descs=[dict(d) for d in descs], desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v66.py：cave 允许 stock 全零/本包；hook 允许 stock 原字/本包 b；"
                             "--min：cave EXP=全零（新电源周期首次安装）、hook 现场只读"),
        judge=dict(
            codes=["DRIVE_DESC_IS_SDM10", "OTHER_SDM_SLOT", "GEOM_FIELDS",
                   "PROBE_NOT_INSTALLED", "PROBE_NOT_TRIGGERED"],
            primary=[
                "DRIVE_DESC_IS_SDM10 = 存在 LR==0x89B748 且 x0==0x1_1EAF9F60 的样本"
                "（G2 desc 构建实际使用的就是 SDM10）",
                "OTHER_SDM_SLOT = 存在 LR==0x89B748 且 x0 命中 24 项 SDM 表其它 23 项之一"
                "（报告 id/slot/file；说明 T0[46] 未改到 10 / 走了别的 id）",
                "GEOM_FIELDS = 每个样本的 +8E/+A2/+B0/+8A..+8D/+A0 与原值对照，"
                "并给 G2 两道门结论（+8E==0 ⇒ 全清；+A2==0 或 +B0==0 ⇒ 几何 udiv 除 0 ⇒ 仍全清；"
                "两者非 0 ⇒ desc[0..3]=1111）",
            ],
            missing_bytes="若 DRIVE_DESC_IS_SDM10 且 GEOM=stock（全 0）⇒ 缺的正是 "
                          "file 0x20C3FEE(+8E)/0x20C4002(+A2 u16)/0x20C4010(+B0 u16)"
                          "（最小 5B 补丁）；若 +A0 仍 0 ⇒ 192B canonical 整块也未打",
            conclusion="① IS_SDM10 且 GEOM 已 h1v3 ⇒ 数据补丁运行期已生效，G2 仍清则看几何值/其它；"
                       "② IS_SDM10 且 GEOM=stock ⇒ 60p 确实消费我们改的 SDM10，但 +8E/+A2/+B0 未生效"
                       "（h1v3 payload 未在录制前同 boot 生效 / 只写了字段级未含这 5B）；"
                       "③ OTHER_SDM_SLOT/id7 ⇒ [ctx+0x1B0] 根本没指向 SDM10（T0[46] 未=10 或回退描述符）；"
                       "④ LR 里完全没有 0x89B748 样本 ⇒ G2 desc 构建链本轮未执行/未采样"),
        selftest=dict(pass_count=len(PASS), fail_count=len(FAIL)),
    )
    (HERE / "build_v66.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    print("\n=== v6.6 build OK ===")
    print("  cave file %#06x len %dB (%d 条)  VA %#x  PA %#x  [%#x..%#x]"
          % (CAVE_FILE, total, ninsn, cave_va, APP_PA + CAVE_FILE, CAVE_FILE, CAVE_FILE + total))
    print("  NEW=%dB descs=%d NEW sha=%s" % (len(NEW), len(descs),
                                             hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    print("  hook file %#08x: %s -> %s（b cave）"
          % (SITE_FILE, SITE_STOCK.to_bytes(4, "little").hex(), new_word.to_bytes(4, "little").hex()))
    print("  cave 尾部重放：%s（b 0x983630）" % patched[0]["word_hex"])
    print("  hole PA %#x off %#x..%#x  magic %#x" %
          (HOLE_PA, HOLE_PA + HOLE["off"], HOLE_WRITE_MAX, HOLE["magic"]))
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A002000 / FLAGS=1")
    print("  ！离线断言 PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())

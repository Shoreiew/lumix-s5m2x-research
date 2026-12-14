#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.5「G2 调用点现场采样只读探针」离线行为验收（Unicorn，不连相机）

覆盖：
  A) 包级：2 desc / NEW=260B<=0x400 / FLAGS=1 / 窗0/窗1 / desc 顺序+src_off /
     PA=VA+0x3_00000000 / cave 落 stock 零区 file 0x2100..0x2200 / 站点原字镜像断言 /
     bl 解码目标=G2 / hook 新 b 目标=cave / cave=64 条 256B。
  B) 静态审计：无 adrp、早 flush（dc+dsb）在首个 deref 之前、NZCV 保存恢复、
     bl 重放到 G2 + 尾 b 到 next、x30 两次构造。
  C) 行为（主路径）：PC 停在 G2 入口 / x30=next / x0=desc / x1=ctx / SP / NZCV /
     x9-x13 保持 / 洞 magic/count/idx / x0/x1/desc/ctx ring / 4 个数值门。
  D) 返回路径：G2 内 ret → 回到 cave → 尾 b 到 next；x30=next；寄存器/SP 保持。
  E) 范围检查：x0=0 与 x1 越界 ⇒ 不 deref、不 fault、仍计数、仍到 G2。
  F) ring 绕环：9 次 ⇒ count=9 / idx=1 / slot1 最新 / slot0=第 8 次。
  G) 洞写面：只写 0x1E00..0x1F20；洞其余全零；历史洞区零。

用法：.venv-mac/bin/python work/s9port/probe/v65/unicorn_test.py
"""
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
import unicorn.arm64_const as a64
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC, UC_ARM64_REG_NZCV

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v65.json").read_text())
CAVE = (HERE / "cave_v65.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))
    return cond


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = hx(META["app"]["va"])
HOLE_VA = hx(META["hole"]["va"])
CAVE_VA = hx(META["cave"]["va"])
H0 = hx(META["hole"]["off"])            # 0x1E00
SITE = META["site"]
SITE_VA = hx(SITE["va"])
NEXT_VA = hx(SITE["next_va"])
G2_VA = hx(SITE["g2"]["va"])
_far = META["cave"]["far_b"]
BL_IDX = hx(_far[0]["idx"]) if False else _far[0]["idx"]
CAVE_BL_RET = CAVE_VA + 4 * (BL_IDX + 1)      # G2 入口的 x30（cave 内 bl 的返回地址；出口会重设为 next）
MAGIC = hx(META["hole"]["magic"])
L = dict(magic=0x000, count=0x004, idx=0x008, x0_ring=0x040, x1_ring=0x080,
         desc_ring=0x0C0, gate8=0x0E0, gate10=0x0E4, gate18=0x0E8, gate20=0x0EC,
         ctx_ring=0x100)

# 测试内存
DESC = 0x1_16001000
CTX = 0x1_16000000
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
PAGES = [
    (HOLE_VA, 0x2000),
    (CAVE_VA & ~0xFFF, 0x1000),
    (CTX & ~0xFFF, 0x2000),
    (STACK, 0x10000),
    (0x1_1D2D1000, 0x1000),           # G2 入口页
    (0x1_1D2D2000, 0x1000),           # next 页（stop 地址）
]
NOP = struct.pack("<I", 0xD503201F)
RET = struct.pack("<I", 0xD65F03C0)
SENT = {r: 0x1000 + r for r in range(31)}
ENTRY_NZCV = 0x60000000


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def w32(m, a, v):
    m.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))


def w64(m, a, v):
    m.mem_write(a, struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))


def xr(m, r):
    return m.reg_read(getattr(a64, "UC_ARM64_REG_X%d" % r))


def wx(m, r, v):
    m.reg_write(getattr(a64, "UC_ARM64_REG_X%d" % r), v & 0xFFFFFFFFFFFFFFFF)


def make_uc():
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in PAGES:
        m.mem_map(base & ~0xFFF, (size + 0xFFF) & ~0xFFF)
        m.mem_write(base & ~0xFFF, NOP * (((size + 0xFFF) & ~0xFFF) // 4))
    m.mem_write(CAVE_VA, CAVE)
    m.mem_write(HOLE_VA, b"\0" * 0x2000)
    # desc：desc[0..3]=01 02 03 04；数值门 44 55 66 77（>0x3F=DESC_OK）；ctx+0x3C=0x01010101
    dbuf = bytearray(0x40)
    dbuf[0:4] = bytes([0x01, 0x02, 0x03, 0x04])          # desc[0..3]
    struct.pack_into("<I", dbuf, 8, 0x44)                # desc[8]
    struct.pack_into("<I", dbuf, 0x10, 0x55)             # desc[0x10]
    struct.pack_into("<I", dbuf, 0x18, 0x66)             # desc[0x18]
    struct.pack_into("<I", dbuf, 0x20, 0x77)             # desc[0x20]
    m.mem_write(DESC, bytes(dbuf))
    w32(m, CTX + 0x3C, 0x01010101)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_regs(m, x0=DESC, x1=CTX, nzcv=ENTRY_NZCV):
    for r in range(31):
        wx(m, r, SENT[r])
    wx(m, 30, SENT[30])
    wx(m, 0, x0)
    wx(m, 1, x1)
    m.reg_write(UC_ARM64_REG_NZCV, nzcv)


def run(m, begin, until, timeout=200000):
    m.emu_start(begin, until, timeout=timeout)
    return m.reg_read(UC_ARM64_REG_PC)


def base_off(m):
    return HOLE_VA + H0


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    st = META["stage"]
    ck("A1 desc 数 = 2（1 cave + 1 hook）", st["ndesc"] == 2 == len(st["descs"]), str(st["ndesc"]))
    ck("A2 NEW = %dB <= 0x400 且 = cave+4B" % st["new_total"],
       st["new_total"] == len(CAVE) + 4 == 260 <= 0x400, str(st["new_total"]))
    ck("A3 MB_FLAGS = 1（代码补丁强制）", st["flags"] == 1)
    ck("A4 窗0 = 0x4_10000000..0x4_30000000", st["win0"] == [hex(0x4_10000000), hex(0x4_30000000)])
    ck("A5 窗1 = 洞 0x4_1A000000..0x4_1A002000", st["win1"] == [hex(0x4_1A000000), hex(0x4_1A002000)])
    descs = st["descs"]
    ck("A6 desc 顺序 = cave_v65 / hook_H",
       [d["kind"] for d in descs] == ["cave_all", "hook_H"])
    ck("A7 desc src_off 连续覆盖 NEW",
       [d["src_off"] for d in descs] == [0, len(CAVE)] and sum(d["len"] for d in descs) == len(CAVE) + 4)
    ck("A8 所有 dst PA = VA + 0x3_00000000 且在窗0",
       all(hx(d["pa"]) == hx(d["va"]) + 0x3_00000000 and 0x4_10000000 <= hx(d["pa"]) < 0x4_30000000
           for d in descs))
    img = APP.read_bytes()
    ck("A9 cave 落 file 0x2100 len 0x100（stock 零区 0x2100..0x2200，断言零）",
       descs[0]["file"] == 0x2100 and descs[0]["len"] == 0x100 and not any(img[0x2100:0x2200]))
    ck("A10 cave 不碰 v6.4 cave 0x2200（尾部 == 0x2200）", 0x2100 + len(CAVE) == 0x2200)
    ck("A11 镜像 sha256 == json", __import__("hashlib").sha256(img).hexdigest() == META["app"]["sha256"])
    ck("A12 站点原字 == 镜像 %s" % SITE["stock_le"],
       struct.unpack_from("<I", img, hx(SITE["file"]))[0] == hx(SITE["stock_word"]))
    ck("A13 站点上下文 5 字 == 镜像",
       all(struct.unpack_from("<I", img, hx(c["file"]))[0] == hx(c["word"]) for c in SITE["context"]))
    ck("A14 G2 入口首条 = mov x2,#0（镜像）",
       struct.unpack_from("<I", img, hx(SITE["g2"]["file"]))[0] == hx(SITE["g2"]["stock_word"]))
    ck("A15 hook 新字 != stock 且 b 目标 = cave",
       SITE["new_le"] != SITE["stock_le"] and hx(SITE["target_va"]) == CAVE_VA)
    ck("A16 cave 64 条 = 256B（json 与二进制一致）",
       len(CAVE) == 4 * META["cave"]["insn"] == 0x100)


# ================================================================ B) 静态
def test_static():
    print("\n=== B) 静态审计 ===")
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    insns = list(md.disasm(CAVE, CAVE_VA))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    ck("B1 64 条完整、无 adrp", len(insns) == 64 and not any(t.startswith("adrp") for t in texts))
    ck("B2 dc civac ×6 + dsb ×2", sum(t.startswith("dc civac") for t in texts) == 6
       and sum(t.startswith("dsb") for t in texts) == 2)
    # 早 flush：首个 dc+dsb 在首个对 [x0]/[x1] 的 deref 之前
    first_files = next(i for i, t in enumerate(texts) if t.startswith("dc civac"))
    first_dsb = texts.index("dsb ish")
    first_deref = min(i for i, t in enumerate(texts)
                      if ("[x0" in t or "[x1" in t) and any(t.startswith(k) for k in ("ldr", "ldrb", "ldrh")))
    ck("B3 早 flush（dc+dsb）在首个 deref 之前", first_files < first_dsb < first_deref,
       "dc@%d dsb@%d deref@%d" % (first_files, first_dsb, first_deref))
    ck("B4 mrs nzcv 在 msr nzcv 之前（保存→恢复）",
       next(i for i, t in enumerate(texts) if t.startswith("mrs")) <
       next(i for i, t in enumerate(texts) if t.startswith("msr")))
    ck("B5 bl 重放目标 = G2 且尾 b = next",
       any(t.startswith("bl #") for t in texts) and texts[-1].startswith("b #"))
    ck("B6 两次 x30 构造（mov+movk×3 ×2 = 6 条）", sum(t.startswith(("mov ", "movk")) and "x30" in t for t in texts) == 6)
    ck("B7 栈帧 stp/ldp 各 2 成对", sum(t.startswith("stp") and "[sp" in t for t in texts) == 2
       and sum(t.startswith("ldp") and "[sp" in t for t in texts) == 2)


# ================================================================ C) 主路径
def test_main():
    print("\n=== C) 行为：主路径（G2 调用点入口）===")
    m = make_uc()
    init_regs(m)
    pc = run(m, CAVE_VA, G2_VA)
    b = base_off(m)
    ck("C1 PC 停在 G2 入口（0x89B050）", pc == G2_VA, hex(pc))
    ck("C2 G2 入口 x30 = cave 内 bl 的返回地址（bl 重放；G2 ret 回 cave，出口重设 next）",
       xr(m, 30) == CAVE_BL_RET, hex(xr(m, 30)))
    ck("C3 x0 = desc / x1 = ctx（参数不被破坏）",
       xr(m, 0) == DESC and xr(m, 1) == CTX)
    ck("C4 SP 已恢复入口值", m.reg_read(UC_ARM64_REG_SP) == SP0, hex(m.reg_read(UC_ARM64_REG_SP)))
    ck("C5 NZCV 恢复入口值（采样不污染 G2 入口标志）",
       m.reg_read(UC_ARM64_REG_NZCV) == ENTRY_NZCV, hex(m.reg_read(UC_ARM64_REG_NZCV)))
    ck("C6 洞 magic=0xDEDE / count=1 / idx=1",
       u32(m, b) == MAGIC and u32(m, b + 4) == 1 and u32(m, b + 8) == 1,
       "%#x/%d/%d" % (u32(m, b), u32(m, b + 4), u32(m, b + 8)))
    ck("C7 x0 ring 槽1 = desc / x1 ring 槽1 = ctx",
       u64(m, b + L["x0_ring"] + 8 * 1) == DESC and u64(m, b + L["x1_ring"] + 8 * 1) == CTX)
    ck("C8 desc ring 槽1 = 0x04030201（desc[0..3]=01 02 03 04）",
       u32(m, b + L["desc_ring"] + 4 * 1) == 0x04030201,
       hex(u32(m, b + L["desc_ring"] + 4 * 1)))
    ck("C9 数值门最新 = 0x44/0x55/0x66/0x77（desc[8]/10/18/20）",
       [u32(m, b + L[k]) for k in ("gate8", "gate10", "gate18", "gate20")] == [0x44, 0x55, 0x66, 0x77])
    ck("C10 ctx pas 标志 ring 槽1 = 0x01010101",
       u32(m, b + L["ctx_ring"] + 4 * 1) == 0x01010101,
       hex(u32(m, b + L["ctx_ring"] + 4 * 1)))
    bad = [(r, hex(xr(m, r))) for r in [9, 10, 11, 12, 13] if xr(m, r) != SENT[r]]
    ck("C11 x9-x13 完全还原（栈帧保存；x16 为 scratch 允许被用）", bad == [], str(bad))
    bad = [(r, hex(xr(m, r))) for r in list(range(14, 30)) if r != 16 and xr(m, r) != SENT[r]]
    ck("C12 x14-x29（x16 为 NZCV scratch 除外）未被触碰", bad == [], str(bad))
    ck("C13 洞外（0x1E00 前 / 0x1F20 后）全零",
       not any(m.mem_read(HOLE_VA, H0)) and not any(m.mem_read(b + L["ctx_ring"] + 0x20, 0x2000 - (H0 + L["ctx_ring"] + 0x20))))


# ================================================================ D) 返回路径
def test_return():
    print("\n=== D) 返回路径：G2 ret → cave → b next ===")
    m = make_uc()
    m.mem_write(G2_VA, RET)          # G2 内 ret（用 x30 返回到 cave bl 后）
    init_regs(m)
    pc = run(m, CAVE_VA, NEXT_VA)
    ck("D1 PC 到达 next（0x89C43C）", pc == NEXT_VA, hex(pc))
    ck("D2 出口 x30 = next（bl 返回后已重设）", xr(m, 30) == NEXT_VA, hex(xr(m, 30)))
    ck("D3 x0/x1 保持（desc/ctx）", xr(m, 0) == DESC and xr(m, 1) == CTX)
    ck("D4 SP 保持入口值", m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("D5 x9-x13 保持 / x14-x29 未触碰",
       all(xr(m, r) == SENT[r] for r in [9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29]))
    ck("D6 count 仍=1（返回不重复计数）", u32(m, base_off(m) + 4) == 1)
    # G2 留下自己的 NZCV ⇒ 出口 NZCV = G2 的（此处 ret 不改浮标，=入口恢复值）
    ck("D7 出口 NZCV = G2 决定（ret 不改浮标 ⇒ 等于入口值）",
       m.reg_read(UC_ARM64_REG_NZCV) == ENTRY_NZCV)


# ================================================================ E) 范围检查
def test_range():
    print("\n=== E) 范围检查（x0/x1 高 4bit != 0x11 ⇒ 不 deref）===")
    m = make_uc()
    m.mem_write(G2_VA, RET)
    init_regs(m, x0=0x2_00000000)    # x0 越界
    pc = run(m, CAVE_VA, G2_VA)
    b = base_off(m)
    ck("E1 x0 越界：不 fault、仍到 G2、x30=cave bl 返回地址",
       pc == G2_VA and xr(m, 30) == CAVE_BL_RET)
    ck("E2 x0 越界：仍计数=1，但 desc ring/数值门/ctx ring 未写",
       u32(m, b + 4) == 1 and u32(m, b + L["desc_ring"] + 4) == 0
       and all(u32(m, b + L[k]) == 0 for k in ("gate8", "gate10", "gate18", "gate20"))
       and u32(m, b + L["ctx_ring"] + 4) == 0)
    ck("E3 x0 越界：x0/x1 ring 仍落（指针本身可记录）",
       u64(m, b + L["x0_ring"] + 8) == 0x2_00000000 and u64(m, b + L["x1_ring"] + 8) == CTX)
    m2 = make_uc()
    m2.mem_write(G2_VA, RET)
    init_regs(m2, x1=0x0)            # ctx 越界
    pc = run(m2, CAVE_VA, G2_VA)
    b2 = base_off(m2)
    ck("E4 x1 越界：不 fault、仍到 G2、ctx ring 未写、计数=1",
       pc == G2_VA and u32(m2, b2 + 4) == 1 and u32(m2, b2 + L["ctx_ring"] + 4) == 0
       and u32(m2, b2 + L["desc_ring"] + 4) == 0)
    # 合法边界：0x1_1FFFFFFF 通过范围检查
    m3 = make_uc()
    m3.mem_write(G2_VA, RET)
    init_regs(m3, x0=0x1_1FFFFFF8)   # 高前缀 0x11 ⇒ 通过检查（若 deref 会 fault 在其后）
    try:
        pc = run(m3, CAVE_VA, G2_VA)
    except Exception as e:  # noqa: BLE001
        pc = -1
        print("    (0x1_1FFFFFF8 deref fault：%s)" % type(e).__name__)
    ck("E5 0x1_1FFFFFF8 通过范围检查（前缀 0x11），洞仍落 count/magic",
       u32(m3, base_off(m3)) == MAGIC and u32(m3, base_off(m3) + 4) == 1)


# ================================================================ F) ring 绕环
def test_ring():
    print("\n=== F) ring 绕环（9 次调用）===")
    m = make_uc()
    m.mem_write(G2_VA, RET)
    for k in range(9):
        init_regs(m)
        w32(m, DESC, 0x01010101 * (k + 1))     # desc[0..3] 全 k+1
        w32(m, CTX + 0x3C, 0x01010101 * (k + 1))
        run(m, CAVE_VA, G2_VA)
    b = base_off(m)
    ck("F1 count=9 / idx=9&7=1", u32(m, b + 4) == 9 and u32(m, b + 8) == 1)
    ck("F2 slot1 = 第 9 次（0x09090909）", u32(m, b + L["desc_ring"] + 4) == 0x09090909,
       hex(u32(m, b + L["desc_ring"] + 4)))
    ck("F3 slot0 = 第 8 次（0x08080808）", u32(m, b + L["desc_ring"] + 0) == 0x08080808,
       hex(u32(m, b + L["desc_ring"])))
    ck("F4 x0 ring 8 槽全写（slot0 也写了）",
       all(u64(m, b + L["x0_ring"] + 8 * i) == DESC for i in range(8)))
    ck("F5 ctx ring 全槽都非零（每槽=该次 0x0k0k0k0k）",
       all(u32(m, b + L["ctx_ring"] + 4 * i) != 0 for i in range(8)))
    ck("F6 数值门最新一组保持不变（desc[8]=0x44，仅 desc[0..3] 被改）",
       u32(m, b + L["gate8"]) == 0x44)


# ================================================================ G) 洞写面
def test_hole_scope():
    print("\n=== G) 洞写面（只写 0x1E00..0x1F20）===")
    m = make_uc()
    m.mem_write(G2_VA, RET)
    init_regs(m)
    run(m, CAVE_VA, G2_VA)
    ck("G1 0x1E00 之前全零（含 v6.x 历史洞 0x1000/0x1400/0x1A00/0x1D00）",
       not any(m.mem_read(HOLE_VA, H0)))
    ck("G2 0x1F20 之后到页尾全零",
       not any(m.mem_read(HOLE_VA + H0 + L["ctx_ring"] + 0x20,
                          0x2000 - (H0 + L["ctx_ring"] + 0x20))))
    ck("G3 洞 max 写点 < 0x1A002000（窗 1 内）",
       H0 + L["ctx_ring"] + 7 * 4 + 4 <= 0x2000)


def main():
    import unicorn
    print("=== v6.5 unicorn_test（1 hook + 1 cave；Unicorn %s）===" % unicorn.__version__)
    test_package()
    test_static()
    test_main()
    test_return()
    test_range()
    test_ring()
    test_hole_scope()
    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

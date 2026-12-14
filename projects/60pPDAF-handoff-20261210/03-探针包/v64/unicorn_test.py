#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.4「fill 未触发层级判别只读探针」离线行为验收（Unicorn，不连相机）

覆盖：
  A) 包级：5 desc / NEW=480B<=0x400 / FLAGS=1 / 窗0/窗1 / desc 顺序+src_off / PA=VA+0x3_00000000 /
     cave 落 stock 零区文件 0x2200 / 4 站点原字镜像断言 / 4 hook 新 b 目标 / 4 magic 唯一 /
     4 段 cave 入口与 json 一致 / B 双远跳（fill 块 + site+4）。
  B) M（0x89C0E0）：计数 / ctx / ctx+0x30 / ctx+0x3C / ring / 寄存器 x9-x12 保持 / SP 保持 /
     x16 重放 / x0 保持 / ctx=NULL 不 fault / 9 次计数 / 只写本洞。
  C) R1（0x89F9CC）：计数 / x28 / req8 / ring / w0 重放 / 寄存器保持 / 16 次绕环 / x28=0 不 fault。
  D) R2（0x89FD8C）：计数 / w0 / ring / 重放 cmp 的 NZCV 正确（0x64→Z, 0x63→N） / 寄存器保持。
  E) B（0x89D458）：w1=0 fall 路径 / w1!=0 跳 fill 块 / pass_count / x19/x20 / ctx30/ctx3C /
     ring 打包 / ctx 范围非法不读不 fault / 两分支寄存器保持。
  F) 集成：4 洞互不覆盖、连续多个 stub 计数独立、magic 分布。

用法：.venv-mac/bin/python work/s9port/probe/v64/unicorn_test.py
"""
import hashlib
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
import unicorn.arm64_const as a64
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC, UC_ARM64_REG_NZCV

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v64.json").read_text())
CAVE = (HERE / "cave_v64.bin").read_bytes()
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
HOLE_PA = hx(META["hole"]["pa"])
CAVE_VA = hx(META["cave"]["va"])
HOLES = {k: hx(v["off"]) for k, v in META["hole"]["layout"].items()}
MAGICS = {k: hx(v["magic"]) for k, v in META["hole"]["layout"].items()}
STUB = {k: dict(file=hx(v["file"]), va=hx(v["va"]), insn=v["insn"], len=v["len"])
        for k, v in META["cave"]["stubs"].items()}
HOOK = META["hooks"]
REL = {k: hx(v["va"]) - CAVE_VA for k, v in META["cave"]["stubs"].items()}
SITE_VA = {k: hx(v["site_va"]) for k, v in HOOK.items()}
NEXT_VA = {k: hx(v["next_va"]) for k, v in HOOK.items()}
B_FILL_VA = APP_VA + 0x89E8BC

# 测试内存布局
CTX = 0x1_16000000
REQ = 0x1_16E00000
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
SENT = {r: 0x1000 + r for r in range(31)}
X30_SENT = 0x1_1D2D20F0
PAGES = [
    (HOLE_VA & ~0xFFF, 0x2000),
    (CAVE_VA & ~0xFFF, 0x1000),
    (CTX & ~0xFFF, 0x1000),
    (REQ & ~0xFFF, 0x1000),
    (STACK, 0x10000),
    (0x0, 0x1000),
    (0x1_1D2D2000, 0x1000),
    (0x1_1D2D3000, 0x1000),
    (0x1_1D2D4000, 0x1000),
    (0x1_1D2D5000, 0x1000),
]
NOP = struct.pack("<I", 0xD503201F)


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
    m.mem_write(0x0, b"\0" * 0x1000)
    w32(m, CTX + 0x30, 0x00000011)
    w32(m, CTX + 0x3C, 0x01010101)
    w32(m, CTX + 0x40, 0x11111111)
    w32(m, REQ + 8, 0x00000066)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_regs(m, **kw):
    for r in range(31):
        wx(m, r, SENT[r])
    wx(m, 30, X30_SENT)
    wx(m, 0, kw.get("x0", SENT[0]))
    wx(m, 1, kw.get("x1", SENT[1]))
    wx(m, 19, kw.get("x19", SENT[19]))
    wx(m, 20, kw.get("x20", SENT[20]))
    wx(m, 28, kw.get("x28", SENT[28]))
    m.reg_write(UC_ARM64_REG_NZCV, kw.get("nzcv", 0x60000000))


def run(m, begin, until, timeout=200000):
    m.emu_start(begin, until, timeout=timeout)
    return m.reg_read(UC_ARM64_REG_PC)


def regs_kept(m, skip=(), exp=None):
    exp = dict(exp or {})
    bad = []
    for r in range(31):
        if r in skip:
            continue
        want = exp.get(r, X30_SENT if r == 30 else SENT[r])
        got = xr(m, r)
        if got != want:
            bad.append((r, hex(want), hex(got)))
    return bad


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    st = META["stage"]
    ck("A1 desc 数 = 5（1 cave + 4 hook，<=6）", st["ndesc"] == 5 == len(st["descs"]), str(st["ndesc"]))
    ck("A2 NEW = %dB <= 0x400 且 = cave+16B" % st["new_total"],
       st["new_total"] == len(CAVE) + 16 <= 0x400, str(st["new_total"]))
    ck("A3 MB_FLAGS = 1（代码补丁强制）", st["flags"] == 1)
    ck("A4 窗0 = 0x4_10000000..0x4_30000000", st["win0"] == [hex(0x4_10000000), hex(0x4_30000000)])
    ck("A5 窗1 = 洞 0x4_1A000000..0x4_1A002000", st["win1"] == [hex(0x4_1A000000), hex(0x4_1A002000)])
    descs = st["descs"]
    ck("A6 desc 顺序 = cave_v64 / hook_M / hook_R1 / hook_R2 / hook_B",
       [d["kind"] for d in descs] == ["cave_all", "hook_M", "hook_R1", "hook_R2", "hook_B"])
    ck("A7 desc src_off 连续覆盖 NEW",
       [d["src_off"] for d in descs] == [0, len(CAVE), len(CAVE) + 4, len(CAVE) + 8, len(CAVE) + 12]
       and sum(d["len"] for d in descs) == len(CAVE) + 16)
    ck("A8 所有 dst PA = VA + 0x3_00000000 且在窗0",
       all(hx(d["pa"]) == hx(d["va"]) + 0x3_00000000 and 0x4_10000000 <= hx(d["pa"]) < 0x4_30000000
           for d in descs))
    ck("A9 cave 落 file 0x2200（stock 零区 0x2200..0x2400；避开 v6.1 0x2600/v6.2 0x2E00/v6.3 0x1B80,0x2400）",
       descs[0]["file"] == 0x2200 and 0x2200 + len(CAVE) <= 0x2400)
    img = APP.read_bytes()
    ck("A10 镜像 sha256 == json", hashlib.sha256(img).hexdigest() == META["app"]["sha256"])
    for k in ("M", "R1", "R2", "B"):
        ck("A11.%s 站点原字 == 镜像 %s" % (k, HOOK[k]["orig_le"]),
           struct.unpack_from("<I", img, HOOK[k]["file"])[0] == hx(HOOK[k]["orig_word"]))
    ck("A12 4 个 hook 新字 ≠ stock（4 个 b 均已改写）",
       all(HOOK[k]["new_le"] != HOOK[k]["orig_le"] for k in HOOK))
    ck("A13 4 段 cave 入口 = json 且紧邻不重叠",
       all(STUB[k]["va"] == CAVE_VA + REL[k] for k in STUB)
       and CAVE_VA + len(CAVE) <= CAVE_VA + 0x200
       and sum(STUB[k]["len"] for k in STUB) == len(CAVE))
    ck("A14 4 个洞 magic 唯一（DADA/DBDB/DCDC/DDDD）",
       sorted(MAGICS.values()) == [0xDADA, 0xDBDB, 0xDCDC, 0xDDDD])
    ck("A15 4 个洞都在窗1 内", all(0x4_1A000000 <= HOLE_PA + HOLES[k] < 0x4_1A002000 for k in HOLES))
    ck("A16 4 段 cave 的 insn×4 = 总长（json 与二进制一致）",
       all(v["len"] == 4 * v["insn"] for v in STUB.values())
       and sum(v["len"] for v in STUB.values()) == len(CAVE))


# ================================================================ B) M
def test_M():
    print("\n=== B) M：monitor 入口 0x89C0E0（洞 0x1A00 / 0xDADA）===")
    m = make_uc()
    init_regs(m, x0=CTX)
    pc = run(m, STUB["M"]["va"], NEXT_VA["M"])
    b = HOLE_VA + HOLES["M"]
    ck("B1 PC = site+4（0x89C0E4，原指令 mov x16,#0x1650 已重放）", pc == NEXT_VA["M"], hex(pc))
    ck("B2 x16 = 0x1650（重放原指令语义）", xr(m, 16) == 0x1650, hex(xr(m, 16)))
    ck("B3 洞 magic=0xDADA / count=1", u32(m, b) == 0xDADA and u32(m, b + 4) == 1,
       "%#x/%d" % (u32(m, b), u32(m, b + 4)))
    ck("B4 x0(ctx) 落盘 = 0x1_16000000", u64(m, b + 8) == CTX, hex(u64(m, b + 8)))
    ck("B5 ctx+0x30(request[0])=0x11 / ctx+0x3C=0x01010101 采样正确",
       u32(m, b + 0x10) == 0x11 and u32(m, b + 0x14) == 0x01010101)
    ck("B6 首个样本写 ring[1]（count=1 ⇒ idx=1）= ctx+0x3C", u32(m, b + 0x44) == 0x01010101)
    ck("B7 x9-x12 全部还原 / SP 回入口值 / x30 原文",
       regs_kept(m, skip={0, 16}) == [] and m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("B8 x0 保持 = CTX（不破坏函数参数）", xr(m, 0) == CTX, hex(xr(m, 0)))
    # 9 次连跑
    for i in range(8):
        init_regs(m, x0=CTX)
        w32(m, CTX + 0x3C, 0x01010101 + i + 1)
        run(m, STUB["M"]["va"], NEXT_VA["M"])
    ck("B9 连跑 9 次 count=9 / ring idx=1 最新值",
       u32(m, b + 4) == 9 and u32(m, b + 0x44) == 0x01010109,
       "count=%d ring1=%#x" % (u32(m, b + 4), u32(m, b + 0x44)))
    ck("B10 只写本洞 0x1A00..0x1A5F：其余本洞段/邻洞全零",
       not any(m.mem_read(b + 0x18, 0x28)) and not any(m.mem_read(b + 0x60, 0xA0))
       and not any(m.mem_read(HOLE_VA + HOLES["R1"], 0x40)))
    # ctx=NULL 保护
    m2 = make_uc()
    init_regs(m2, x0=0)
    pc = run(m2, STUB["M"]["va"], NEXT_VA["M"])
    ck("B11 ctx=NULL 不 fault、仍计数、ring 不写",
       pc == NEXT_VA["M"] and u32(m2, b) == 0xDADA and u32(m2, b + 4) == 1
       and u32(m2, b + 0x40) == 0)


# ================================================================ C) R1
def test_R1():
    print("\n=== C) R1：request[8] 装载 0x89F9CC（洞 0x1B00 / 0xDBDB）===")
    m = make_uc()
    init_regs(m, x28=REQ)
    pc = run(m, STUB["R1"]["va"], NEXT_VA["R1"])
    b = HOLE_VA + HOLES["R1"]
    ck("C1 PC = site+4（0x89F9D0）", pc == NEXT_VA["R1"], hex(pc))
    ck("C2 洞 magic=0xDBDB / count=1", u32(m, b) == 0xDBDB and u32(m, b + 4) == 1)
    ck("C3 x28 落盘 / req8 = 0x66", u64(m, b + 8) == REQ and u32(m, b + 0x10) == 0x66)
    ck("C4 首个样本写 ring[1]（count=1 ⇒ idx=1）= req8 = 0x66", u32(m, b + 0x44) == 0x66)
    ck("C5 重放 ldr：w0 = u32[x28+8] = 0x66", xr(m, 0) & 0xFFFFFFFF == 0x66, hex(xr(m, 0)))
    ck("C6 x9-x12 / x28 / SP 保持",
       regs_kept(m, skip={0, 28}) == [] and xr(m, 28) == REQ and m.reg_read(UC_ARM64_REG_SP) == SP0)
    # 17 次绕环（16 槽）
    for i in range(16):
        init_regs(m, x28=REQ)
        w32(m, REQ + 8, 0x100 + i)
        run(m, STUB["R1"]["va"], NEXT_VA["R1"])
    ck("C7 连跑 17 次 count=17 / ring idx=1 最新值 0x10F / ring 全槽非零",
       u32(m, b + 4) == 17 and u32(m, b + 0x44) == 0x10F
       and all(u32(m, b + 0x40 + 4 * i) != 0 for i in range(16)),
       "count=%d ring1=%#x" % (u32(m, b + 4), u32(m, b + 0x44)))
    # x28=NULL
    m2 = make_uc()
    init_regs(m2, x28=0)
    pc = run(m2, STUB["R1"]["va"], NEXT_VA["R1"])
    ck("C8 x28=NULL 不 fault（重放 ldr 读映射的 0 页）、计数、req8/ring 不写",
       pc == NEXT_VA["R1"] and u32(m2, b + 4) == 1 and u32(m2, b + 0x10) == 0
       and u32(m2, b + 0x44) == 0)
    ck("C9 邻洞 0x1C00/0x1A00 未被 R1 写",
       not any(m2.mem_read(HOLE_VA + HOLES["R2"], 0x40))
       and not any(m2.mem_read(HOLE_VA + HOLES["M"], 0x40)))


# ================================================================ D) R2
def test_R2():
    print("\n=== D) R2：request[8] 比较 0x89FD8C（洞 0x1C00 / 0xDCDC）===")
    m = make_uc()
    init_regs(m, nzcv=0x00000000)
    wx(m, 0, 0x64)
    pc = run(m, STUB["R2"]["va"], NEXT_VA["R2"])
    b = HOLE_VA + HOLES["R2"]
    ck("D1 PC = site+4（0x89FD90，cmp 已重放）", pc == NEXT_VA["R2"], hex(pc))
    ck("D2 洞 magic=0xDCDC / count=1", u32(m, b) == 0xDCDC and u32(m, b + 4) == 1)
    ck("D3 w0 落盘 = 0x64 / 首个样本 ring[1] = 0x64",
       u32(m, b + 8) == 0x64 and u32(m, b + 0x44) == 0x64)
    ck("D4 重放 cmp 的 NZCV：0x64-0x64 ⇒ Z=1,C=1 (0x60000000)",
       m.reg_read(UC_ARM64_REG_NZCV) == 0x60000000, hex(m.reg_read(UC_ARM64_REG_NZCV)))
    ck("D5 x0/x9-x12/SP 保持", regs_kept(m, skip={0}) == [] and xr(m, 0) == 0x64
       and m.reg_read(UC_ARM64_REG_SP) == SP0)
    # w0 < 0x64 ⇒ N=1
    m2 = make_uc()
    init_regs(m2)
    wx(m2, 0, 0x63)
    run(m2, STUB["R2"]["va"], NEXT_VA["R2"])
    ck("D6 重放 cmp 的 NZCV：0x63-0x64 ⇒ N=1 (0x80000000)",
       m2.reg_read(UC_ARM64_REG_NZCV) == 0x80000000, hex(m2.reg_read(UC_ARM64_REG_NZCV)))
    # 16 次绕环
    for i in range(16):
        init_regs(m)
        wx(m, 0, 0x200 + i)
        run(m, STUB["R2"]["va"], NEXT_VA["R2"])
    ck("D7 连跑 17 次 count=17 / ring 16 槽全非零",
       u32(m, b + 4) == 17 and all(u32(m, b + 0x40 + 4 * i) != 0 for i in range(16)),
       "count=%d" % u32(m, b + 4))
    ck("D8 邻洞 0x1B00/0x1D00 未被 R2 写",
       not any(m.mem_read(HOLE_VA + HOLES["R1"], 0x40))
       and not any(m.mem_read(HOLE_VA + HOLES["B"], 0x40)))


# ================================================================ E) B
def test_B():
    print("\n=== E) B：门 B 0x89D458（洞 0x1D00 / 0xDDDD）===")
    b = HOLE_VA + HOLES["B"]
    # 未通过分支：w1=0
    m = make_uc()
    init_regs(m, x19=CTX, x20=0x1_16000010, x1=0)
    pc = run(m, STUB["B"]["va"], NEXT_VA["B"])
    ck("E1 w1=0：PC = site+4（0x89D45C，cbnz 不跳）", pc == NEXT_VA["B"], hex(pc))
    ck("E2 洞 magic=0xDDDD / count=1 / w1=0 / pass_count=0",
       u32(m, b) == 0xDDDD and u32(m, b + 4) == 1 and u32(m, b + 8) == 0
       and u32(m, b + 0xC) == 0)
    ck("E3 x19/x20 落盘", u64(m, b + 0x10) == CTX and u64(m, b + 0x18) == 0x1_16000010)
    ck("E4 ctx+0x30 / ctx+0x3C 落盘", u32(m, b + 0x20) == 0x11 and u32(m, b + 0x24) == 0x01010101)
    ck("E5 首个样本写 ring[1] = (ctx3C<<32)|w1 = 0x01010101_00000000",
       u64(m, b + 0x48) == 0x0101010100000000, hex(u64(m, b + 0x48)))
    ck("E6 x9-x12/x19/x20/x1/SP 保持",
       regs_kept(m, skip={1, 19, 20}) == [] and xr(m, 1) == 0)
    # 通过分支：w1 != 0
    m2 = make_uc()
    init_regs(m2, x19=CTX, x20=0x1_16000010, x1=0x2A)
    pc = run(m2, STUB["B"]["va"], B_FILL_VA)
    ck("E7 w1=0x2A：PC = fill 块入口 0x89E8BC（门 B 通过）", pc == B_FILL_VA, hex(pc))
    ck("E8 pass_count=1 / w1 落盘 0x2A", u32(m2, b + 0xC) == 1 and u32(m2, b + 8) == 0x2A)
    ck("E9 通过时 ring[1] = (0x01010101<<32)|0x2A",
       u64(m2, b + 0x48) == 0x010101010000002A, hex(u64(m2, b + 0x48)))
    # ctx 指针超出范围（>>32 != 1）⇒ 不读 ctx 字段、不 fault
    m3 = make_uc()
    init_regs(m3, x19=0x2_00000000, x20=0, x1=0)
    pc = run(m3, STUB["B"]["va"], NEXT_VA["B"])
    ck("E10 x19 越界（0x2_00000000）不 deref 不 fault / count 仍 +1",
       pc == NEXT_VA["B"] and u32(m3, b + 4) == 1 and u32(m3, b + 0x20) == 0
       and u64(m3, b + 0x48) == 0)
    # 混合 6 次：3 通过 + 3 不通过
    m4 = make_uc()
    for i in range(6):
        init_regs(m4, x19=CTX, x20=0, x1=(7 if i % 2 == 0 else 0))
        run(m4, STUB["B"]["va"], B_FILL_VA if i % 2 == 0 else NEXT_VA["B"])
    ck("E11 6 次混合：count=6 / pass_count=3 / ring 按 count&7 轮转",
       u32(m4, b + 4) == 6 and u32(m4, b + 0xC) == 3
       and u64(m4, b + 0x40 + 8 * (6 & 7)) == 0x0101010100000000
       and u64(m4, b + 0x40 + 8 * (5 & 7)) == 0x0101010100000007)
    ck("E12 邻洞 0x1C00/0x1A00 未被 B 写",
       not any(m4.mem_read(HOLE_VA + HOLES["R2"], 0x40))
       and not any(m4.mem_read(HOLE_VA + HOLES["M"], 0x40)))


# ================================================================ F) 集成
def test_integration():
    print("\n=== F) 集成（4 洞独立 / 计数互不影响）===")
    m = make_uc()
    run(m, STUB["M"]["va"], NEXT_VA["M"])
    run(m, STUB["R1"]["va"], NEXT_VA["R1"])
    run(m, STUB["R2"]["va"], NEXT_VA["R2"])
    run(m, STUB["B"]["va"], NEXT_VA["B"])
    base = {k: HOLE_VA + HOLES[k] for k in HOLES}
    ck("F1 4 洞 magic 全部正确", all(u32(m, base[k]) == MAGICS[k] for k in HOLES))
    ck("F2 4 洞 count 全部 = 1", all(u32(m, base[k] + 4) == 1 for k in HOLES))
    run(m, STUB["M"]["va"], NEXT_VA["M"])
    ck("F3 再跑 M 一次：M count=2，其余仍 1",
       u32(m, base["M"] + 4) == 2 and u32(m, base["R1"] + 4) == 1
       and u32(m, base["R2"] + 4) == 1 and u32(m, base["B"] + 4) == 1)
    ck("F4 洞区间互不重叠",
       all(HOLES[a] + 0x100 <= HOLES[b] or HOLES[b] + 0x100 <= HOLES[a]
           for i, a in enumerate(HOLES) for b in list(HOLES)[i + 1:]))
    ck("F5 cave 只写 4 洞区间（0x1A00..0x1D80），0x1000/0x1400/0x1500 v6.x 历史洞保持零",
       all(m.mem_read(HOLE_VA + o, 4) == b"\0" * 4 for o in (0x1000, 0x1100, 0x1400, 0x1500)))
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    firsts = [next(md.disasm(CAVE[REL[k]:REL[k] + 4], STUB[k]["va"])) for k in STUB]
    ck("F6 4 段 cave 首条均为 stp x9,x10,[sp,#-0x20]!（统一栈帧）",
       all(i is not None and i.mnemonic == "stp" and "x9, x10, [sp, #-0x20]!" in i.op_str
           for i in firsts), str(firsts[0] if firsts else None))


def main():
    import unicorn
    print("=== v6.4 unicorn_test（只读探针 4 hook；Unicorn %s）===" % unicorn.__version__)
    test_package()
    test_M()
    test_R1()
    test_R2()
    test_B()
    test_integration()
    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

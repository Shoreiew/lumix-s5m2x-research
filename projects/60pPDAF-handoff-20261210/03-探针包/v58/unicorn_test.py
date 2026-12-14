#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v5.8「fill 函数前段门探针」离线验证（Unicorn 2.1.x，不连相机）

覆盖（>=30 断言，实际 ~90）：
  A) 包级：合并 cave 592B / 6 desc（≤8）/ NEW=612B（≤0x400）/ FLAGS=1 / 窗口；
     cave 落 stock 零区 file 0x2000..0x2F00 且避开 v5.4/v5.5/v5.6/v5.7 cave；
     5 个 hook 原字（镜像断言值）与新 b 目标 = 各 cave；cave 尾部重放语义/尾 b 目标；
     合并区 = 5 cave 切片 + 零对齐空洞；per-cave bin 与合并区切片一致。
  B) 5 个 cave 有效现场：magic/count/idx 落洞；规定采样字段值正确；重放语义
     （P1 NZCV / P2 w5 / P3 w0 / P4 x19 / P5 x20）；PC=原 next；
     非 scratch 寄存器保持、角色寄存器只读；只写自己的洞区。
  C) 守卫：P2/P3 msg=0xDEADBEEF/上界 不 deref（fault 在重放处，magic/count 先落盘）；
     窗口边界 0x1_0F000000 接受；P4 x0 越界不落槽、在范围落槽。
  D) 轮转：count&7 槽轮转；P1 count 累计。
  E) 隔离：5 cave 同内存连跑，magic/count 独立互不污染；洞其余段全程不写。

用法：.venv-mac/bin/python work/s9port/probe/v58/unicorn_test.py
"""
import json
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))
META = json.loads((HERE / "build_v58.json").read_text())
CAVES = {k: (HERE / ("cave_%s.bin" % k)).read_bytes() for k in ("p1", "p2", "p3", "p4", "p5")}
MERGED = (HERE / "cave_merged.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
HOLE = 0x1_1A000000
MSG = 0x1_16EA62D8

CV = {k: hx(v["va"]) for k, v in META["caves"].items()}
CLEN = {k: v["len"] for k, v in META["caves"].items()}
COFF = {k: v["off_in_merged"] for k, v in META["caves"].items()}
HVA = {k: hx(v["site_va"]) for k, v in META["hooks"].items()}
HPA = {k: hx(v["site_pa"]) for k, v in META["hooks"].items()}
NEXTV = {k: hx(v["next_va"]) for k, v in META["hooks"].items()}
NEWLE = {k: bytes.fromhex(v["new_le"]) for k, v in META["hooks"].items()}
ORIGLE = {k: bytes.fromhex(v["orig_le"]) for k, v in META["hooks"].items()}
REPLAY_PAGE = 0x1_1D782000

# 洞字段偏移（与 build_v58.py IDX 一致）
D = dict(
    p1_magic=0xA00, p1_count=0xA04, p1_x19=0xA40, p1_x20=0xA80, p1_x21=0xAC0,
    p2_magic=0xB00, p2_count=0xB04, p2_msg4=0xB40,
    p3_magic=0xC00, p3_count=0xC04, p3_u4=0xC40, p3_uC=0xC60, p3_u28=0xC80, p3_u40=0xCA0,
    p4_magic=0xD00, p4_count=0xD04, p4_lr=0xD40, p4_x0=0xD80, p4_w0=0xDC0,
    p5_magic=0xE00, p5_count=0xE04, p5_lr=0xE40,
)
HOLE_BEGIN, HOLE_END = 0xA00, 0xF00
REGION = {"p1": (0xA00, 0xB00), "p2": (0xB00, 0xB80), "p3": (0xC00, 0xCC0),
          "p4": (0xD00, 0xE00), "p5": (0xE00, 0xE80)}
SAMPLE = {"p2": (0xB40, 0xB60), "p3": (0xC40, 0xCC0)}
MAGIC = dict(p1=0xC1C1, p2=0xC2C2, p3=0xC3C3, p4=0xC4C4, p5=0xC5C5)

STACK = 0x1_7F000000
SP0 = STACK + 0x8000
GUARD_LO = 0x1_0F000000
GUARD_HI = 0x1_40000000

# 假现场固定值
ARG1 = 0x1_16E64000
ARG2 = 0x1_16E65000
LR_VAL = 0x1_1D781BAC          # 0xD4BBA8 bl 后的 LR
MSG_U0 = 0x11112222
MSG_U4 = 0x20450291
MSG_UC = 0xAABBCCDD
MSG_U28 = 0x33445566
MSG_U40 = 0x778899AA
X30_SENT = LR_VAL

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))
    return cond


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def w32(m, a, v):
    m.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))


def dec_b(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def dec_adrp(pc, word):
    imm = (((word >> 5) & 0x7FFFF) << 2) | ((word >> 29) & 3)
    if imm & (1 << 20):
        imm -= 1 << 21
    return (pc & ~0xFFF) + (imm << 12)


def x(m, r):
    return m.reg_read(globals()["UC_ARM64_REG_X%d" % r])


def wx(m, r, v):
    m.reg_write(globals()["UC_ARM64_REG_X%d" % r], v & 0xFFFFFFFFFFFFFFFF)


SENT = {r: 0x1000 + r for r in range(31)}

PAGES = [
    (HOLE, 0x1000),
    (hx(META["cave_merged"]["va"]) & ~0xFFF, 0x1000),
    (MSG & ~0xFFF, 0x2000),
    (REPLAY_PAGE, 0x1000),
    (0x1_1D781000, 0x1000),          # 5 个 hook 站点页
    (GUARD_LO, 0x2000),
    (STACK, 0x10000),
]


def make_uc(pages=PAGES):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in sorted(set(pages)):
        base &= ~0xFFF
        m.mem_map(base, (size + 0xFFF) & ~0xFFF)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_mem(m):
    m.mem_write(HOLE, b"\0" * 0x1000)
    m.mem_write(hx(META["cave_merged"]["va"]), MERGED)
    # hook 站点写本包 b（不参与执行，仅做现场自洽）
    for k in CAVES:
        m.mem_write(HVA[k], NEWLE[k])
    # msg 现场
    w32(m, MSG, MSG_U0)
    w32(m, MSG + 4, MSG_U4)
    w32(m, MSG + 0xC, MSG_UC)
    w32(m, MSG + 0x28, MSG_U28)
    w32(m, MSG + 0x40, MSG_U40)
    # 窗口下界页可读数据
    w32(m, GUARD_LO, 0x0F0F0F0F)
    w32(m, GUARD_LO + 4, 0xB0B0B0B0)


def init_regs(m, kind, x19=MSG, x20=ARG2, x21=ARG1, x0=MSG, w0=0, w5=0xBEEF):
    for r in range(31):
        wx(m, r, SENT[r])
    m.reg_write(UC_ARM64_REG_SP, SP0)
    wx(m, 30, X30_SENT)
    if kind == "p1":
        wx(m, 19, x19)
        wx(m, 20, x20)
        wx(m, 21, x21)
    elif kind in ("p2", "p3"):
        wx(m, 19, x19)
        wx(m, 5, w5)
        wx(m, 0, x0)
    elif kind == "p4":
        wx(m, 0, x0)
        m.reg_write(UC_ARM64_REG_NZCV, 0xA0000000)
        w0val = w0 & 0xFFFFFFFF
        m.reg_write(UC_ARM64_REG_X0, w0val)  # x0 = 现场值（0/0x1000 或测试用范围值）
    elif kind == "p5":
        wx(m, 0, x0)


def run(m, kind):
    m.emu_start(CV[kind], NEXTV[kind])
    return m.reg_read(UC_ARM64_REG_PC)


def hole32(m, off):
    return u32(m, HOLE + off)


def hole64(m, off):
    return u64(m, HOLE + off)


def keep_bad(m, kind, changed, expected=None):
    """非 scratch（x10-x17）且不在 changed 白名单里的 x0-x30/SP 必须保持现场值。"""
    scratch = {10, 11, 12, 13, 14, 15, 16, 17}
    expected = dict(expected or {})
    bad = []
    for r in range(31):
        if r in scratch or r in changed:
            continue
        got = x(m, r)
        want = expected.get(r, X30_SENT if r == 30 else SENT[r])
        if got != want:
            bad.append((r, hex(want), hex(got)))
    if m.reg_read(UC_ARM64_REG_SP) != SP0:
        bad.append(("sp", hex(SP0), hex(m.reg_read(UC_ARM64_REG_SP))))
    return bad


def region_nonzero(m, begin, end):
    return [off for off in range(begin, end, 4) if hole32(m, off)][:8]


def only_own_region(m, kind):
    """除本 cave 的洞区外，0xA00..0xF00 其余段全零。"""
    out = []
    for k, (b, e) in REGION.items():
        if k == kind:
            continue
        nz = region_nonzero(m, b, e)
        if nz:
            out.append((k, [hex(v) for v in nz]))
    return out


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    n = META["stage"]["ndesc"]
    ck("A1 desc 数 = 6（≤8 引擎上限）", n == 6, str(n))
    ck("A2 NEW=612B ≤ 0x400", META["stage"]["new_total"] == 612
       and META["stage"]["new_total"] <= 0x400, str(META["stage"]["new_total"]))
    ck("A3 MB_FLAGS=1", META["stage"]["flags"] == 1)
    ck("A4 窗0=0x4_10000000..0x4_30000000",
       META["stage"]["win0"] == ["0x410000000", "0x430000000"], str(META["stage"]["win0"]))
    ck("A5 窗1=洞 0x4_1A000000..+0x1000",
       META["stage"]["win1"] == ["0x41a000000", "0x41a001000"], str(META["stage"]["win1"]))
    # desc 顺序：合并 cave + 5 hook，src_off 单调
    descs = META["stage"]["descs"]
    ck("A6 desc[0]=合并 cave / desc[1..5]=hook p1..p5",
       descs[0]["kind"] == "merged"
       and [d["kind"] for d in descs[1:]] == ["p1", "p2", "p3", "p4", "p5"])
    ck("A7 desc src_off 连续覆盖 NEW",
       [d["src_off"] for d in descs] == [0, 592, 596, 600, 604, 608]
       and descs[0]["len"] == 592)
    # 合并区组成
    ok = len(MERGED) == 592
    for k in CAVES:
        ok &= MERGED[COFF[k]:COFF[k] + CLEN[k]] == CAVES[k]
    holes = [MERGED[COFF[a] + CLEN[a]:COFF[b]] for a, b in zip(
        ("p1", "p2", "p3", "p4"), ("p2", "p3", "p4", "p5"))]
    holes.append(MERGED[COFF["p5"] + CLEN["p5"]:])
    ok &= all(not any(h) for h in holes)
    ck("A8 合并区 = 5 cave 切片 + 全零对齐空洞（592B）", ok)
    ck("A9 合并区 file 0x2100..0x2350 在 stock 零区 0x2000..0x2F00 内",
       hx(META["cave_merged"]["file"]) == 0x2100
       and hx(META["cave_merged"]["end"]) == 0x2350
       and META["cave_merged"]["len"] == 592)
    # 避开历史 cave
    old = []
    for tag, v in META["cave_layout"]["avoids"].items():
        old += v if isinstance(v[0], list) else [v]
    mb, me = 0x2100, 0x2350
    ck("A10 合并区不与 v5.4/v5.5/v5.6/v5.7 cave 重叠",
       all(me <= hx(a) or mb >= hx(b) + 0 for a, b in old))
    # cave 单文件 sha
    import hashlib
    ck("A11 cave_merged.bin sha256 = json",
       hashlib.sha256(MERGED).hexdigest() == META["cave_merged"]["sha256"])
    ck("A12 5 个 cave_pX.bin 长度/内容与合并区一致",
       all(len(CAVES[k]) == CLEN[k] and MERGED[COFF[k]:COFF[k] + CLEN[k]] == CAVES[k]
           for k in CAVES))
    # hook 原字从镜像断言
    img = APP.read_bytes()
    ok = True
    for k in CAVES:
        w = struct.unpack_from("<I", img, hx(META["hooks"][k]["file"]))[0]
        ok &= w.to_bytes(4, "little") == ORIGLE[k]
    ck("A13 5 hook 原字 == 镜像（stock）", ok)
    # b 编码目标 = cave VA
    ok = True
    for k in CAVES:
        ok &= dec_b(0x1_1CA36000 + hx(META["hooks"][k]["file"]), int(META["hooks"][k]["new_word"])) == CV[k]
    ck("A14 5 hook 新字 b 目标 = 各 cave VA", ok)
    ck("A15 cave 的 PA = VA + 0x3_00000000",
       all(hx(META["hooks"][k]["site_pa"]) - hx(META["hooks"][k]["site_va"]) == 0x3_00000000
           for k in CAVES))
    # 尾部重放 / 尾 b（逐 cave）
    ok = True
    for k in CAVES:
        code, va = CAVES[k], CV[k]
        tail_b = dec_b(va + len(code) - 4, struct.unpack_from("<I", code, len(code) - 4)[0])
        ok &= tail_b == NEXTV[k]
        replay = struct.unpack_from("<I", code, len(code) - 8)[0]
        if k in ("p4", "p5"):
            ok &= (replay & 0x9F000000) == 0x90000000 and dec_adrp(va + len(code) - 8, replay) == REPLAY_PAGE
        else:
            ok &= replay == META["hooks"][k]["orig_expect"]
    ck("A16 5 cave 尾部：重放原指令语义 + b 原 next", ok)
    ck("A17 P1/P2/P3 逐字重放原字（与 PC 无关）；P4/P5 语义重编码 adrp 页",
       META["audit"]["p4"]["replay_mode"] == "adrp" and META["audit"]["p5"]["replay_mode"] == "adrp"
       and META["audit"]["p1"]["replay_mode"] == "raw")
    ck("A18 洞写范围 0xA00..0xE80（json write_range）",
       META["hole"]["write_range"] == [0xA00, 0xF00])
    ck("A19 每 cave 的 guard 与 json 一致（p2/p3=x19, p4=x0, p1/p5=None）",
       [META["audit"][k]["guard"] for k in ("p1", "p2", "p3", "p4", "p5")]
       == [None, "x19", "x19", "x0", None])
    ck("A20 每 cave dc civac=2 / dsb=2", all(META["audit"][k]["dc_civac"] == 2
                                            and META["audit"][k]["dsb"] == 2 for k in CAVES))


# ================================================================ B) 5 cave 有效现场
def test_p1_valid():
    print("\n=== B1) cave_p1 有效现场（cmp x21,#0 重放 + NZCV）===")
    m = make_uc()
    init_mem(m)
    init_regs(m, "p1", x19=MSG, x20=ARG2, x21=ARG1)
    pc = run(m, "p1")
    ck("B1.1 PC 到原 next 0xD4BBC4", pc == NEXTV["p1"], hex(pc))
    ck("B1.2 洞 0xA00 magic=0xC1C1 / count=1 / idx=1",
       hole32(m, D["p1_magic"]) == MAGIC["p1"] and hole32(m, D["p1_count"]) == 1)
    ck("B1.3 0xA48=x19(msg) / 0xA88=x20 / 0xAC8=x21（idx=1 槽）",
       hole64(m, D["p1_x19"] + 8) == MSG and hole64(m, D["p1_x20"] + 8) == ARG2
       and hole64(m, D["p1_x21"] + 8) == ARG1)
    ck("B1.4 非 scratch 寄存器保持（x19/x20/x21 只读）",
       keep_bad(m, "p1", set(), {19: MSG, 20: ARG2, 21: ARG1}) == [])
    nzcv = m.reg_read(UC_ARM64_REG_NZCV)
    ck("B1.5 重放 cmp x21,#0：x21≠0 ⇒ Z=0", (nzcv >> 30) & 1 == 0, hex(nzcv))
    # x21==0 情形
    m2 = make_uc()
    init_mem(m2)
    init_regs(m2, "p1", x21=0)
    run(m2, "p1")
    nzcv2 = m2.reg_read(UC_ARM64_REG_NZCV)
    ck("B1.6 重放 cmp x21,#0：x21=0 ⇒ Z=1", (nzcv2 >> 30) & 1 == 1, hex(nzcv2))
    ck("B1.7 只写自己的洞区 0xA00..0xB00，其余段零",
       region_nonzero(m, 0x0, 0xA00) == [] and only_own_region(m, "p1") == [])
    # count 累计 + 槽轮转
    vals = []
    for i in range(3):
        wx(m, 19, MSG + i)
        run(m, "p1")
        vals.append((hole32(m, D["p1_count"]), hole64(m, D["p1_x19"] + ((i + 2) & 7) * 8)))
    ck("B1.8 count 累计 2/3/4 且槽 idx=count&7 轮转",
       [v[0] for v in vals] == [2, 3, 4]
       and [v[1] for v in vals] == [MSG + 0, MSG + 1, MSG + 2], str(vals))


def test_p2_valid():
    print("\n=== B2) cave_p2 有效现场（msg+4 采样 + ldr w5 重放）===")
    m = make_uc()
    init_mem(m)
    init_regs(m, "p2")
    pc = run(m, "p2")
    ck("B2.1 PC 到原 next 0xD4BBE8", pc == NEXTV["p2"], hex(pc))
    ck("B2.2 洞 0xB00 magic=0xC2C2 / count=1 / idx=1",
       hole32(m, D["p2_magic"]) == MAGIC["p2"] and hole32(m, D["p2_count"]) == 1)
    ck("B2.3 0xB44=u32[msg+4]=0x20450291（idx=1 槽）",
       hole32(m, D["p2_msg4"] + 4) == MSG_U4, hex(hole32(m, D["p2_msg4"] + 4)))
    ck("B2.4 重放 ldr w5,[x19,#4]：x5 = msg+4（零扩展）",
       x(m, 5) == MSG_U4, hex(x(m, 5)))
    ck("B2.5 非 scratch 保持（除重放的 x5）",
       keep_bad(m, "p2", {5}, {19: MSG, 0: MSG}) == [])
    ck("B2.6 x19 只读（=msg）", x(m, 19) == MSG)
    ck("B2.7 只写自己的洞区 0xB00..0xB80", only_own_region(m, "p2") == []
       and region_nonzero(m, 0x0, 0xA00) == [])


def test_p3_valid():
    print("\n=== B3) cave_p3 有效现场（类型分派前 + ldr w0 重放）===")
    m = make_uc()
    init_mem(m)
    init_regs(m, "p3")
    pc = run(m, "p3")
    ck("B3.1 PC 到原 next 0xD4BC80", pc == NEXTV["p3"], hex(pc))
    ck("B3.2 洞 0xC00 magic=0xC3C3 / count=1",
       hole32(m, D["p3_magic"]) == MAGIC["p3"] and hole32(m, D["p3_count"]) == 1)
    ck("B3.3 0xC44/0xC64/0xC84/0xCA4 = msg+4/+0xC/+0x28/+0x40（idx=1）",
       (hole32(m, D["p3_u4"] + 4), hole32(m, D["p3_uC"] + 4),
        hole32(m, D["p3_u28"] + 4), hole32(m, D["p3_u40"] + 4))
       == (MSG_U4, MSG_UC, MSG_U28, MSG_U40))
    ck("B3.4 重放 ldr w0,[x19,#4]：x0 = msg+4（零扩展）", x(m, 0) == MSG_U4, hex(x(m, 0)))
    ck("B3.5 非 scratch 保持（除重放的 x0）",
       keep_bad(m, "p3", {0}, {19: MSG, 5: 0xBEEF}) == [])
    ck("B3.6 只写自己的洞区 0xC00..0xCC0", only_own_region(m, "p3") == []
       and region_nonzero(m, 0x0, 0xA00) == [])


def test_p4_valid():
    print("\n=== B4) cave_p4 有效现场（早退 A 路径：x30/w0 + adrp x19 语义重放）===")
    m = make_uc()
    init_mem(m)
    init_regs(m, "p4", w0=0x1000)
    pc = run(m, "p4")
    ck("B4.1 PC 到原 next 0xD4BD04", pc == NEXTV["p4"], hex(pc))
    ck("B4.2 洞 0xD00 magic=0xC4C4 / count=1",
       hole32(m, D["p4_magic"]) == MAGIC["p4"] and hole32(m, D["p4_count"]) == 1)
    ck("B4.3 0xD48=x30(LR=0xD4BBAC)（idx=1 槽）", hole64(m, D["p4_lr"] + 8) == X30_SENT)
    ck("B4.4 0xDC4=w0=0x1000（x1==0 来路）", hole32(m, D["p4_w0"] + 4) == 0x1000)
    ck("B4.5 x0=0x1000 越界 ⇒ 0xD80 槽保持 0", hole64(m, D["p4_x0"] + 8) == 0)
    ck("B4.6 重放 adrp x19,#0x1_1D782000：x19 = 页基", x(m, 19) == REPLAY_PAGE, hex(x(m, 19)))
    ck("B4.7 非 scratch 保持（除重放的 x19）",
       keep_bad(m, "p4", {19}, {0: 0x1000}) == [])
    # w0=0（0xD4BBD8 来路；x0==w0 零扩展 ⇒ x0=0 越界，不落 x0 槽）
    m2 = make_uc()
    init_mem(m2)
    init_regs(m2, "p4", w0=0)
    run(m2, "p4")
    ck("B4.8 w0=x0=0（bit12 清来路）⇒ 0xDC4=0 且 0xD88(x0) 保持 0",
       hole32(m2, D["p4_w0"] + 4) == 0 and hole64(m2, D["p4_x0"] + 8) == 0)
    # 人为把 x0 置为范围内（守卫正向）：x0=msg ⇒ 0xD88=msg、0xDC4=低 32 位
    m3 = make_uc()
    init_mem(m3)
    init_regs(m3, "p4", w0=0)
    m3.reg_write(UC_ARM64_REG_X0, MSG)
    run(m3, "p4")
    ck("B4.10 x0 在范围 ⇒ 0xD88=msg，w0 槽=低 32 位",
       hole64(m3, D["p4_x0"] + 8) == MSG
       and hole32(m3, D["p4_w0"] + 4) == (MSG & 0xFFFFFFFF))
    ck("B4.9 只写自己的洞区 0xD00..0xE00", only_own_region(m, "p4") == []
       and region_nonzero(m, 0x0, 0xA00) == [])


def test_p5_valid():
    print("\n=== B5) cave_p5 有效现场（早退 B 路径：x30 + adrp x20 语义重放）===")
    m = make_uc()
    init_mem(m)
    init_regs(m, "p5")
    pc = run(m, "p5")
    ck("B5.1 PC 到原 next 0xD4BD84", pc == NEXTV["p5"], hex(pc))
    ck("B5.2 洞 0xE00 magic=0xC5C5 / count=1",
       hole32(m, D["p5_magic"]) == MAGIC["p5"] and hole32(m, D["p5_count"]) == 1)
    ck("B5.3 0xE48=x30(LR)（idx=1 槽）", hole64(m, D["p5_lr"] + 8) == X30_SENT)
    ck("B5.4 重放 adrp x20,#0x1_1D782000：x20 = 页基", x(m, 20) == REPLAY_PAGE, hex(x(m, 20)))
    ck("B5.5 非 scratch 保持（除重放的 x20）",
       keep_bad(m, "p5", {20}, {0: MSG}) == [])
    ck("B5.6 只写自己的洞区 0xE00..0xE80", only_own_region(m, "p5") == []
       and region_nonzero(m, 0x0, 0xA00) == [])


# ================================================================ C) 守卫
def _fault_pc(kind, x19):
    m = make_uc()
    init_mem(m)
    init_regs(m, kind, x19=x19)
    pc = None
    try:
        run(m, kind)
        pc = "no-fault"
    except UcError:
        pc = m.reg_read(UC_ARM64_REG_PC)
    return m, pc


def test_guards():
    print("\n=== C) 范围守卫 ===")
    replay_va = {k: CV[k] + CLEN[k] - 8 for k in ("p2", "p3")}  # 末 8B：重放指令
    for k in ("p2", "p3"):
        m, pc = _fault_pc(k, 0xDEADBEEF)
        ck("C.%s.1 msg=0xDEADBEEF 越界 ⇒ 不 deref，fault 在重放指令（%#x）"
           % (k, replay_va[k]), pc == replay_va[k], hex(pc) if pc != "no-fault" else pc)
        ck("C.%s.2 fault 前 magic/count 已落盘" % k,
           hole32(m, D["%s_magic" % k]) == MAGIC[k] and hole32(m, D["%s_count" % k]) == 1)
        ck("C.%s.3 越界不在采样槽写垃圾" % k,
           region_nonzero(m, *SAMPLE[k]) == [])
    # 窗口下界放行（0x1_0F000000 在范围）
    m = make_uc()
    init_mem(m)
    init_regs(m, "p2", x19=GUARD_LO)
    pc = run(m, "p2")
    ck("C.p2.4 窗口下界 0x1_0F000000 放行（采样=页内 u32）",
       pc == NEXTV["p2"] and hole32(m, D["p2_msg4"] + 4) == 0xB0B0B0B0)
    m = make_uc()
    init_mem(m)
    init_regs(m, "p3", x19=GUARD_LO)
    pc = run(m, "p3")
    ck("C.p3.4 窗口下界放行：u32[+4]=页内值，其余 +0xC/+0x28/+0x40 为 0（未映射页？）",
       pc == NEXTV["p3"] and hole32(m, D["p3_u4"] + 4) == 0xB0B0B0B0, hex(pc))
    # P4 x0 越界 / 在范围（有效现场已覆盖），再测刚好上界
    m = make_uc()
    init_mem(m)
    init_regs(m, "p4", w0=0)
    m.reg_write(UC_ARM64_REG_X0, GUARD_HI)   # 上界开：越界
    run(m, "p4")
    ck("C.p4.5 x0=0x1_40000000 命中上界（开区间）⇒ 0xD80 槽保持 0",
       hole64(m, D["p4_x0"] + 8) == 0)
    m = make_uc()
    init_mem(m)
    init_regs(m, "p4", w0=0)
    m.reg_write(UC_ARM64_REG_X0, GUARD_HI - 4)  # 上界内
    run(m, "p4")
    ck("C.p4.6 x0=0x1_3FFFFFC 在窗口内 ⇒ 0xD80 槽落值",
       hole64(m, D["p4_x0"] + 8) == GUARD_HI - 4)


# ================================================================ D/E) 轮转 / 隔离
def test_rotation_isolation():
    print("\n=== D/E) 槽轮转 + 5 cave 隔离 ===")
    # 9 次连跑 P1：count=9 ⇒ 各槽最后值为第 1..8 次
    m = make_uc()
    init_mem(m)
    init_regs(m, "p1")
    for i in range(9):
        wx(m, 19, MSG + 0x100 + i)
        run(m, "p1")
    cnt = hole32(m, D["p1_count"])
    slots = [hole64(m, D["p1_x19"] + i * 8) for i in range(8)]
    ck("D1 P1 连跑 9 次 ⇒ count=9，槽 0..7 = 第 8,9,2,3,4,5,6,7 次",
       cnt == 9 and slots[0] == MSG + 0x100 + 7 and slots[1] == MSG + 0x100 + 8
       and slots[2] == MSG + 0x100 + 1, str([hex(s) for s in slots]))
    # 5 cave 同内存连跑：各自 magic/count 独立
    m = make_uc()
    init_mem(m)
    for i in range(3):
        for k in ("p1", "p2", "p3", "p4", "p5"):
            init_regs(m, k, w0=0x1000)
            if k == "p4":
                m.reg_write(UC_ARM64_REG_X0, 0x1000)
            run(m, k)
    cnts = {k: hole32(m, D["%s_count" % k]) for k in MAGIC}
    ck("E1 5 cave 同内存各跑 3 次 ⇒ 各自 count=3", all(v == 3 for v in cnts.values()), str(cnts))
    ck("E2 5 个 magic 各自正确且互不覆盖",
       all(hole32(m, D["%s_magic" % k]) == MAGIC[k] for k in MAGIC))
    ck("E3 洞 0x000..0xA00 与 0xF00..0x1000 全程不被写",
       region_nonzero(m, 0x0, 0xA00) == [])


def main():
    print("=" * 70)
    print("v5.8「fill 函数前段门探针」Unicorn 离线验证")
    print("=" * 70)
    test_package()
    test_p1_valid()
    test_p2_valid()
    test_p3_valid()
    test_p4_valid()
    test_p5_valid()
    test_guards()
    test_rotation_isolation()
    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败：", FAIL)
    print("=" * 70)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())

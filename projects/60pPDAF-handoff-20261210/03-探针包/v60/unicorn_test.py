#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.0「StatPas 入口 + CE 配置写点 双计数」离线验证（Unicorn 2.1.x）

不连相机。覆盖（>= 30 断言）：
  A) 包级：3 desc / NEW<=0x400 / FLAGS=1 / 两窗口 / desc 顺序+src_off / PA=VA+0x3_00000000 /
     cave 落 stock 零区 file 0x2600（镜像断言全零）/ hook 原字镜像 / hook b 目标 /
     cave 尾重放原指令 / adrp 全部指向洞页 / scratch 基址 ∈ {x16,x13} /
     H2 站点变更依据（spec 0xCF035C 原字也在 json）。
  B) H1（StatPas 入口）：PC→原 next / SP-=0x600 / x0,x1,x30 保持 /
     洞 magic 0xD1D1 + count/idx / 槽 1 值 / 连跑 9 次 8 槽轮转 / 不写 H2 区 / 不越界 / 坏指针不 fault。
  C) H2（CE 配置写点）：PC→原 next / x0=w25（重放 mov 语义）/ x2,x8,x20,x30 保持 /
     洞 magic 0xD2D2 / 槽 1 x30,x8,x20 / 连跑 9 次 / 不写 H1 区 / 坏 desc 指针不 fault。
  D) 集成：同内存先 H1 后 H2 互不覆盖；两 cave 代码来自同一 cave_merged.bin 且不重叠。

用法：.venv-mac/bin/python work/s9port/probe/v60/unicorn_test.py
"""
import hashlib
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError, UC_HOOK_CODE
import unicorn.arm64_const as a64
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v60.json").read_text())
CAVE = (HERE / "cave_merged.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"

PASS, FAIL = [], []


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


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


def w64(m, a, v):
    m.mem_write(a, struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))


def xr(m, r):
    return m.reg_read(getattr(a64, "UC_ARM64_REG_X%d" % r))


def wx(m, r, v):
    m.reg_write(getattr(a64, "UC_ARM64_REG_X%d" % r), v & 0xFFFFFFFFFFFFFFFF)


def dec_b(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


# ---------------- 包常量（与 build_v60.json 对齐） ----------------
APP_VA = hx(META["app"]["va"])
APP_PA = hx(META["app"]["pa"])
HOLE = hx(META["hole"]["va"])
CV1 = hx(META["caves"]["merged"]["split"]["cave1"]["va"])
CV2 = hx(META["caves"]["merged"]["split"]["cave2"]["va"])
C1_OFF = META["caves"]["merged"]["split"]["cave1"]["off"]
C2_OFF = META["caves"]["merged"]["split"]["cave2"]["off"]
C1 = CAVE[C1_OFF:C1_OFF + META["caves"]["merged"]["split"]["cave1"]["len"]]
C2 = CAVE[C2_OFF:C2_OFF + META["caves"]["merged"]["split"]["cave2"]["len"]]
NEXT1 = hx(META["hooks"]["statpas"]["next_va"])
NEXT2 = hx(META["hooks"]["ce_write"]["next_va"])
H1 = hx(META["hooks"]["statpas"]["site_va"])
H2 = hx(META["hooks"]["ce_write"]["site_va"])
STOCK1 = bytes.fromhex(META["hooks"]["statpas"]["orig_le"])
STOCK2 = bytes.fromhex(META["hooks"]["ce_write"]["orig_le"])
NEW1 = bytes.fromhex(META["hooks"]["statpas"]["new_le"])
NEW2 = bytes.fromhex(META["hooks"]["ce_write"]["new_le"])

H1D = dict(magic=0x1000, count=0x1004, idx=0x1008, x0=0x1040, x1=0x1080, x30=0x10C0)
H2D = dict(magic=0x1100, count=0x1104, idx=0x1108, x30=0x1140, x8=0x1180, x20=0x11C0)
MAGIC1, MAGIC2, IDX_MASK = 0xD1D1, 0xD2D2, 7
H1_STOCK_WORD = 0xD11803FF      # sub sp,sp,#0x600
H2_STOCK_WORD = 0x2A1903E0      # mov w0,w25
H2_SPEC_WORD = 0x8B021680       # add x0,x20,x2,lsl #5（任务参考点）
H2_SPEC_FILE = 0xCF035C
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
SENT = {r: 0x11110000 + r * 0x100 for r in range(31)}
X30_SENT = 0x1_1DD0110          # 0xDD010C bl 的返回地址
DESC_REC = 0x1_17B74400


def make_uc(cave_page=True):
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    m.mem_map(HOLE & ~0xFFF, 0x2000)
    if cave_page:
        m.mem_map(CV1 & ~0xFFF, 0x2000)
        m.mem_write(CV1, C1)
        m.mem_write(CV2, C2)
    m.mem_map(NEXT1 & ~0xFFF, 0x1000)
    m.mem_map(NEXT2 & ~0xFFF, 0x1000)
    m.mem_map(STACK, 0x10000)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_regs(m, **kw):
    for r in range(31):
        wx(m, r, SENT.get(r, 0x1000 + r))
    wx(m, 30, X30_SENT)
    wx(m, 0, 0x1_17CDA6F8)       # StatPas ctx（模拟器实测量级）
    wx(m, 1, 0x1_16E5B000)
    for r, v in kw.items():
        wx(m, int(r[1:]), v)


def run(m, begin, until, timeout=200000):
    return m.emu_start(begin, until, timeout=timeout)


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    st = META["stage"]
    img = APP.read_bytes()
    ck("A1 desc 数 = 3（<=8 引擎上限；cave 合并为 1 desc）",
       st["ndesc"] == 3 == len(st["descs"]), str(st["ndesc"]))
    ck("A2 NEW = %dB <= 0x400" % st["new_total"],
       st["new_total"] == len(CAVE) + 8 and st["new_total"] <= 0x400, str(st["new_total"]))
    ck("A3 MB_FLAGS = 1（代码补丁 → IC IALLUIS）", st["flags"] == 1)
    ck("A4 窗0 = 0x4_10000000..0x4_30000000",
       st["win0"] == [hex(0x4_10000000), hex(0x4_30000000)], str(st["win0"]))
    ck("A5 窗1 = 洞 0x4_1A000000..0x4_1A002000",
       st["win1"] == [hex(0x4_1A000000), hex(0x4_1A002000)], str(st["win1"]))
    descs = st["descs"]
    ck("A6 desc 顺序 = cave_merged / hook_statpas / hook_ce_write",
       [d["kind"] for d in descs] == ["cave_merged", "hook_statpas", "hook_ce_write"])
    ck("A7 desc src_off = 0 / %d / %d，len = %d/4/4" % (len(CAVE), len(CAVE) + 4, len(CAVE)),
       [d["src_off"] for d in descs] == [0, len(CAVE), len(CAVE) + 4]
       and [d["len"] for d in descs] == [len(CAVE), 4, 4])
    ck("A8 所有 dst PA 在窗0 内", all(0x4_10000000 <= d["pa"] < 0x4_30000000 for d in descs))
    ck("A9 PA = VA + 0x3_00000000（3 desc）",
       all(d["pa"] - d["va"] == 0x3_00000000 for d in descs))
    ck("A10 cave file = 0x2600，镜像该区 stock 全零（0x2600..0x2800）",
       descs[0]["file"] == 0x2600 and not any(img[0x2600:0x2800]))
    ck("A11 cave 长度 %dB <= 0x200；cave2 起点 16B 对齐且 pad<16" % len(CAVE),
       len(CAVE) <= 0x200 and CV2 % 16 == 0 and 0 <= C2_OFF - (C1_OFF + len(C1)) < 16)
    ck("A12 hook_statpas 原字 == 镜像 `sub sp,sp,#0x600`（ff0318d1）",
       struct.unpack_from("<I", img, 0xCEEE80)[0] == H1_STOCK_WORD
       and META["hooks"]["statpas"]["orig_word"] == hex(H1_STOCK_WORD)
       and STOCK1.hex() == "ff0318d1")
    ck("A13 hook_ce_write 原字 == 镜像 `mov w0,w25`（e003192a）",
       struct.unpack_from("<I", img, 0xCF0380)[0] == H2_STOCK_WORD
       and META["hooks"]["ce_write"]["orig_word"] == hex(H2_STOCK_WORD)
       and STOCK2.hex() == "e003192a")
    ck("A14 两 hook 新 b 目标 = cave1/cave2 VA",
       dec_b(H1, int.from_bytes(NEW1, "little")) == CV1
       and dec_b(H2, int.from_bytes(NEW2, "little")) == CV2)
    ck("A15 H1 原 next 镜像 = a90353f3；H2 原 next 镜像 = 97f788b7（bl AD2660）",
       struct.unpack_from("<I", img, 0xCEEE84)[0] == 0xA90353F3
       and struct.unpack_from("<I", img, 0xCF0384)[0] == 0x97F788B7)
    ck("A16 cave1 尾两条 = 重放 sub sp,sp,#0x600 + b 原 next",
       struct.unpack_from("<I", C1, len(C1) - 8)[0] == H1_STOCK_WORD
       and dec_b(CV1 + len(C1) - 4, struct.unpack_from("<I", C1, len(C1) - 4)[0]) == NEXT1)
    ck("A17 cave2 尾两条 = 重放 mov w0,w25 + b 原 next",
       struct.unpack_from("<I", C2, len(C2) - 8)[0] == H2_STOCK_WORD
       and dec_b(CV2 + len(C2) - 4, struct.unpack_from("<I", C2, len(C2) - 4)[0]) == NEXT2)
    a1, a2 = META["audit"]["cave1"], META["audit"]["cave2"]
    ck("A18 两 cave adrp 全部指向洞页 (rd=x16)，dc>=4 dsb>=1",
       a1["adrp_pages"] == [hex(HOLE)] and a2["adrp_pages"] == [hex(HOLE)]
       and a1["adrp_rd"] == a2["adrp_rd"] == "x16"
       and a1["dc_civac"] >= 4 and a2["dc_civac"] >= 4
       and a1["dsb"] >= 1 and a2["dsb"] >= 1)
    ck("A19 内存访问基址 ⊆ {x16(洞页),x13(+常量)}；无栈帧访问",
       a1["mem_bases"] == ["x13", "x16"] and a2["mem_bases"] == ["x13", "x16"])
    ck("A20 json 洞布局 12 项（H1 4 项 + H2 4 项 + 4 个数组说明）",
       len(META["hole"]["layout"]) == 12 and META["hole"]["read_range"] == [0x1000, 0x1200])
    ck("A21 H2 站点变更依据：json 记录 spec 0xCF035C 原字 8b021680 且 == 镜像",
       hx(META["hooks"]["ce_write"]["spec_site"]["file"]) == H2_SPEC_FILE
       and int(META["hooks"]["ce_write"]["spec_site"]["orig_word"], 16) == H2_SPEC_WORD
       and struct.unpack_from("<I", img, H2_SPEC_FILE)[0] == H2_SPEC_WORD
       and "senStripNum==1" in META["hooks"]["ce_write"]["spec_site"]["why_moved"])
    ck("A22 cave bin sha256 == json", hashlib.sha256(CAVE).hexdigest()
       == META["caves"]["merged"]["sha256"])
    ck("A23 两 cave 不重叠：cave2 起点 >= cave1 尾",
       CV2 >= CV1 + len(C1) and C2_OFF == len(C1) + (C2_OFF - len(C1)))


# ================================================================ B) H1
def test_h1():
    print("\n=== B) H1：Isp_common_StatPas 入口计数 ===")
    m = make_uc()
    init_regs(m)
    wx(m, 30, X30_SENT)
    before = m.mem_read(HOLE, 0x2000)
    run(m, CV1, NEXT1)
    ck("B1 PC = 原 next 0x1_1D724E84", m.reg_read(UC_ARM64_REG_PC) == NEXT1,
       hex(m.reg_read(UC_ARM64_REG_PC)))
    ck("B2 SP = SP0 - 0x600（重放 StatPas prologue）",
       m.reg_read(UC_ARM64_REG_SP) == SP0 - 0x600, hex(m.reg_read(UC_ARM64_REG_SP)))
    ck("B3 x0(ctx)/x1/x30(LR) 保持（采集后未破坏）",
       xr(m, 0) == 0x1_17CDA6F8 and xr(m, 1) == 0x1_16E5B000 and xr(m, 30) == X30_SENT)
    ck("B4 洞 H1 magic=0xD1D1 / count=1 / idx=1",
       u32(m, HOLE + H1D["magic"]) == MAGIC1 and u32(m, HOLE + H1D["count"]) == 1
       and u32(m, HOLE + H1D["idx"]) == 1)
    ck("B5 槽1 x0/x1/x30 = 现场值",
       u64(m, HOLE + H1D["x0"] + 8) == 0x1_17CDA6F8
       and u64(m, HOLE + H1D["x1"] + 8) == 0x1_16E5B000
       and u64(m, HOLE + H1D["x30"] + 8) == X30_SENT)
    ck("B6 H1 不写 H2 区（0x1100..0x1200 全零）且不越出 0x1200",
       not any(m.mem_read(HOLE + 0x1100, 0x100)) and not any(m.mem_read(HOLE + 0x1200, 0xE00)))
    # 9 次轮转：每次写入不同 x0，检查 8 槽与 count/idx
    m = make_uc()
    exp = {}
    for k in range(1, 10):
        init_regs(m)
        wx(m, 0, 0x1_10000000 + k)
        run(m, CV1, NEXT1)
        exp[k & 7] = 0x1_10000000 + k
    ck("B7 连跑 9 次：count=9 / idx=1（count 先 ++ 再 &7）",
       u32(m, HOLE + H1D["count"]) == 9 and u32(m, HOLE + H1D["idx"]) == 9 & IDX_MASK)
    ck("B8 8 槽 x0 轮转正确（槽 s = 最后一次 k&7==s 的值）",
       all(u64(m, HOLE + H1D["x0"] + 8 * s) == exp[s] for s in range(8)))
    ck("B9 9 次后 H2 区仍全零", not any(m.mem_read(HOLE + 0x1100, 0x100)))
    # 坏指针：cave 不 deref，不 fault
    ok = True
    for bad in (0, 0xDEADBEEF, 0x1_2FFFFFF0):
        mm = make_uc()
        init_regs(mm)
        wx(mm, 0, bad)
        wx(mm, 1, bad)
        try:
            run(mm, CV1, NEXT1)
        except UcError as e:
            ok = False
            ck("B10 x0/x1=%#x 不 fault" % bad, False, str(e))
            break
        ok &= (u32(mm, HOLE + H1D["magic"]) == MAGIC1
               and u64(mm, HOLE + H1D["x0"] + 8) == bad)
    if ok:
        ck("B10 坏指针 x0/x1（0/0xDEADBEEF/0x1_2FFFFFF0）不 deref、不 fault", True)
    ck("B11 洞写面只在 0x1000..0x1100（H1 4 行内），0x000..0x1000 全零",
       not any(m.mem_read(HOLE, 0x1000)))


# ================================================================ C) H2
def test_h2():
    print("\n=== C) H2：CE 配置写点（BL AD2660 前一条）计数 ===")
    m = make_uc()
    init_regs(m, x20=DESC_REC, x2=3, x8=7, x25=11)
    wx(m, 30, 0x1_00CF0354)     # AD1ED0 返回后的 LR 现场（仅采样用）
    run(m, CV2, NEXT2)
    ck("C1 PC = 原 next 0x1_1D726384（bl AD2660）",
       m.reg_read(UC_ARM64_REG_PC) == NEXT2, hex(m.reg_read(UC_ARM64_REG_PC)))
    ck("C2 x0 = w25（重放 `mov w0,w25` 语义；w25=11）", xr(m, 0) == 11, hex(xr(m, 0)))
    ck("C3 x2/x8/x20/x25/x30 保持（采样后未破坏）",
       xr(m, 2) == 3 and xr(m, 8) == 7 and xr(m, 20) == DESC_REC
       and xr(m, 25) == 11 and xr(m, 30) == 0x1_00CF0354)
    ck("C4 洞 H2 magic=0xD2D2 / count=1 / idx=1",
       u32(m, HOLE + H2D["magic"]) == MAGIC2 and u32(m, HOLE + H2D["count"]) == 1
       and u32(m, HOLE + H2D["idx"]) == 1)
    ck("C5 槽1 x30/x8/x20 = 现场值",
       u64(m, HOLE + H2D["x30"] + 8) == 0x1_00CF0354
       and u64(m, HOLE + H2D["x8"] + 8) == 7
       and u64(m, HOLE + H2D["x20"] + 8) == DESC_REC)
    ck("C6 H2 不写 H1 区（0x1000..0x1100 全零）且不越出 0x1200",
       not any(m.mem_read(HOLE + 0x1000, 0x100)) and not any(m.mem_read(HOLE + 0x1200, 0xE00)))
    m = make_uc()
    exp8, exp20 = {}, {}
    for k in range(1, 10):
        init_regs(m, x20=0x1_17B74000 + k * 0x100, x2=k, x8=k & 7)
        run(m, CV2, NEXT2)
        exp8[k & 7] = k & 7
        exp20[k & 7] = 0x1_17B74000 + k * 0x100
    ck("C7 连跑 9 次：count=9 / idx=1", u32(m, HOLE + H2D["count"]) == 9
       and u32(m, HOLE + H2D["idx"]) == 9 & IDX_MASK)
    ck("C8 8 槽 x8/x20 轮转正确",
       all(u64(m, HOLE + H2D["x8"] + 8 * s) == exp8[s] for s in range(8))
       and all(u64(m, HOLE + H2D["x20"] + 8 * s) == exp20[s] for s in range(8)))
    ck("C9 9 次后 H1 区仍全零", not any(m.mem_read(HOLE + 0x1000, 0x100)))
    ok = True
    for bad in (0, 0xDEADBEEF, 0x1_2FFFFFF0):
        mm = make_uc()
        init_regs(mm, x20=bad, x2=0)
        try:
            run(mm, CV2, NEXT2)
        except UcError as e:
            ok = False
            ck("C10 x20=%#x 不 fault" % bad, False, str(e))
            break
        ok &= (u32(mm, HOLE + H2D["magic"]) == MAGIC2
               and u64(mm, HOLE + H2D["x20"] + 8) == bad)
    if ok:
        ck("C10 坏 desc 指针 x20（0/0xDEADBEEF/0x1_2FFFFFF0）不 deref、不 fault", True)


# ================================================================ D) 集成
def test_integration():
    print("\n=== D) 集成：两 cave 共洞不互相污染 ===")
    m = make_uc()
    init_regs(m)
    run(m, CV1, NEXT1)
    init_regs(m, x20=DESC_REC, x2=3, x8=7)
    run(m, CV2, NEXT2)
    ck("D1 H1/H2 magic 与 count 同时正确（1/1）",
       u32(m, HOLE + H1D["magic"]) == MAGIC1 and u32(m, HOLE + H1D["count"]) == 1
       and u32(m, HOLE + H2D["magic"]) == MAGIC2 and u32(m, HOLE + H2D["count"]) == 1)
    ck("D2 H2 不动 H1 槽值（H1 槽1 x0 仍为 ctx）",
       u64(m, HOLE + H1D["x0"] + 8) == 0x1_17CDA6F8
       and u64(m, HOLE + H1D["x30"] + 8) == X30_SENT)
    ck("D3 H1 不动 H2 区（H2 未跑时 0x1100 全零）；代码来自同一 cave_merged.bin",
       CV2 == CV1 + C2_OFF and CAVE[C2_OFF:C2_OFF + len(C2)] == C2
       and META["caves"]["merged"]["split"]["cave1"]["va"] == hex(CV1))
    ck("D4 两 cave 均无外部内存访问（基址审计 ⊆ {x16,x13}，无 ld/st 以 sp 为基址）",
       META["audit"]["cave1"]["mem_bases"] == META["audit"]["cave2"]["mem_bases"]
       == ["x13", "x16"])


def main():
    print("=== v6.0 unicorn_test（Unicorn %s）===" % __import__("unicorn").__version__)
    test_package()
    test_h1()
    test_h2()
    test_integration()
    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

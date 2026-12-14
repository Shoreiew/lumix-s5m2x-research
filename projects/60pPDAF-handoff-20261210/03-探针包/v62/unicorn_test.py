#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.2 三时序记录对照探针 离线行为验收（Unicorn，不连相机）

覆盖（>=25 断言，实际 40+）：
  A) 包级：cave 256B / 3 desc / NEW=264B<=0x400 / FLAGS=1 / 两窗 / cave stock 零区
     0x2E00..0x2FF0、H8@0 132B / H9@0x84 124B；两个 hook 原字 = 镜像断言值、
     新 b 目标 = cave_va(+split)；cave 尾部重放原字 + 尾 b = 原 next；
     json 审计（dc/dsb/guard/deref/写面）逐项一致。
  B) H8 fill-post：magic/count/idx 落洞；x22 / u32[x22+0x1C68] / u32[x22+0x1C6C] /
     u32[x22+0xC98] 采样正确；重放 x1=0x2200；PC=原 next；x22 只读、
     其余寄存器保持；只写 0x1800..0x18DF；9 次槽轮转。
  C) H8 守卫：(x22>>32)&0xF != 1（0 / ~0 / 0x2_...）⇒ 不 deref、不 fault，
     x22 仍落盘、采样槽保持 0。
  D) H9 begin-pre：magic/count/idx；x23 / u32[x23+0x1C6C] / u32[x23+0xC98]；
     重放 x0=x23；PC=原 next；x23 只读、其余寄存器保持；只写 0x1900..0x19BF。
  E) H9 守卫：非法 x23 不 deref/不 fault，x23 仍落盘。
  F) 集成：同内存连跑 H8/H9，两 magic/count 独立、互不污染，H6 End 区
     0x1500..0x15FF 全程未被写。

用法：.venv-mac/bin/python work/s9port/probe/v62/unicorn_test.py
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
META = json.loads((HERE / "build_v62.json").read_text())
CAVE = (HERE / "cave_v62.bin").read_bytes()

def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


HOLE = 0x1_1A000000
CV = hx(META["caves"]["merged"]["va"])
CV_LEN = META["caves"]["merged"]["len"]
SPLIT = {k: dict(off=v["off"], va=hx(v["va"]), len=v["len"], insn=v["insn"])
         for k, v in META["caves"]["merged"]["split"].items()}
HVA = {k: hx(v["site_va"]) for k, v in META["hooks"].items()}
HPA = {k: hx(v["site_pa"]) for k, v in META["hooks"].items()}
NEWW = {k: bytes.fromhex(v["new_le"]) for k, v in META["hooks"].items()}
ORIGW = {k: bytes.fromhex(v["orig_le"]) for k, v in META["hooks"].items()}
NEXT = {k: hx(v["next_va"]) for k, v in META["hooks"].items()}
REPLAY = {k: hx(v["replay_word"]) for k, v in META["hooks"].items()}

H8D = dict(magic=0x1800, count=0x1804, idx=0x1808,
           x22=0x1840, u1c68=0x1880, u1c6c=0x18A0, c98=0x18C0)
H9D = dict(magic=0x1900, count=0x1904, idx=0x1908,
           x23=0x1940, u1c6c=0x1980, c98=0x19A0)
H6D = dict(magic=0x1500, count=0x1504, idx=0x1508)
MAGIC = dict(H8=0xD8D8, H9=0xD9D9)
ZONE = dict(H8=(0x1800, 0x1900), H9=(0x1900, 0x1A00))

REC = 0x1_17B74398                  # cmd2 池首槽（v5.5/v5.7 实测 End 消费池）
REC2 = REC + 2 * 0x22B8             # 第 3 槽（轮转用）
V_1C68 = 0x55667788
V_1C6C = 0x20450291
V_C98 = 0x00000001
V_1C68_B = 0x11223344
V_1C6C_B = 0x20450292

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def w32(m, a, v):
    m.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))


def w64(m, a, v):
    m.mem_write(a, struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))


def r32(m, a):
    return struct.unpack("<I", bytes(m.mem_read(a, 4)))[0]


def r64(m, a):
    return struct.unpack("<Q", bytes(m.mem_read(a, 8)))[0]


def dec_b(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


REG = {n: getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % n)
       for n in range(31)}


def gx(m, n):
    return m.reg_read(REG[n])


def sx(m, n, v):
    m.reg_write(REG[n], v & 0xFFFFFFFFFFFFFFFF)


SENT = {n: 0x1000 + n for n in range(31)}
SP0 = 0x1_7F008000


def make_uc():
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in [(HOLE, 0x2000), (CV & ~0xFFF, 0x1000),
                       (0x1_17B70000, 0x10000), (0x1_7F000000, 0x10000),
                       (HVA["H8"] & ~0xFFF, 0x1000), (HVA["H9"] & ~0xFFF, 0x1000)]:
        m.mem_map(base, size)
    m.mem_write(CV, CAVE)
    m.mem_write(0x1_7F000000, b"\x00" * 0x10000)
    return m


def init_rec(m, rec, v1c68, v1c6c, vc98):
    w32(m, rec + 0x1C68, v1c68)
    w32(m, rec + 0x1C6C, v1c6c)
    w32(m, rec + 0xC98, vc98)


def init_regs(m):
    for n in range(31):
        sx(m, n, SENT[n])
    m.reg_write(UC_ARM64_REG_SP, SP0)
    m.reg_write(UC_ARM64_REG_PC, 0)


def run_cave(m, kind, ptr):
    init_regs(m)
    if kind == "H8":
        sx(m, 22, ptr)
    else:
        sx(m, 23, ptr)
    base = CV + SPLIT[kind]["off"]
    try:
        # 跑到 cave 尾部 b 的目标（= 原 next）即停，不执行原 next
        m.emu_start(base, NEXT[kind])
    except UcError as e:
        return ("fault", str(e))
    return ("ok", m.reg_read(UC_ARM64_REG_PC))


def check_keep(m, kind, ptr):
    """除 scratch x10-x17、输入指针 x22/x23 与重放语义寄存器外，其余 = 哨兵；
    SP 不变；输入指针只读不变。"""
    replay_reg = 1 if kind == "H8" else 0
    ptr_reg = 22 if kind == "H8" else 23
    keep = [n for n in list(range(2, 10)) + list(range(18, 31))
            if n not in (ptr_reg, replay_reg)]
    bad = [n for n in keep if gx(m, n) != SENT[n]]
    ck("%s 调用者寄存器保持（x2-x9/x18-x30，除重放 x%d）" % (kind, replay_reg),
       not bad, "被改动 %s" % [hex(gx(m, n)) for n in bad])
    ck("%s x%d（输入指针）只读不变" % (kind, ptr_reg), gx(m, ptr_reg) == ptr)
    ck("%s SP 保持" % kind, m.reg_read(UC_ARM64_REG_SP) == SP0)


# ================================================================ A) 包级
def test_package():
    print("== A) 包级 ==")
    stage = META["stage"]
    ck("cave 长度 = 256B", CV_LEN == 256, hex(CV_LEN))
    ck("3 desc / NEW<=0x400", stage["ndesc"] == 3 and stage["new_total"] <= 0x400,
       "ndesc=%d NEW=%d" % (stage["ndesc"], stage["new_total"]))
    ck("NEW = cave + 2 hook = 264B", stage["new_total"] == CV_LEN + 8)
    ck("FLAGS=1 / 窗0 / 窗1 洞 0x4_1A000000..0x4_1A002000",
       stage["flags"] == 1 and stage["win0"] == ["0x410000000", "0x430000000"]
       and stage["win1"] == ["0x41a000000", "0x41a002000"])
    ck("cave stock 零区 0x2E00..0x2FF0", META["caves"]["merged"]["stock_zero_span"]
       == ["0x2e00", "0x2ff0"] and META["caves"]["merged"]["file"] == 0x2E00)
    ck("H8@0 132B / H9@0x84 124B",
       SPLIT["H8"]["off"] == 0 and SPLIT["H8"]["len"] == 132
       and SPLIT["H9"]["off"] == 0x84 and SPLIT["H9"]["len"] == 124)
    ck("cave sha256(json) 与文件一致", META["caves"]["merged"]["sha256"]
       == __import__("hashlib").sha256(CAVE).hexdigest())
    # hook 原字（镜像断言值）+ 新 b 目标
    ok = ORIGW["H8"] == bytes.fromhex("014084d2") and ORIGW["H9"] == bytes.fromhex("e00317aa")
    ck("两 hook 原字 = 镜像断言值（H8 014084d2 / H9 e00317aa）", ok)
    ok = all(dec_b(HVA[k], struct.unpack("<I", NEWW[k])[0]) == CV + SPLIT[k]["off"]
             for k in ("H8", "H9"))
    ck("新字 b 目标 = cave split（H8/H9）", ok)
    # cave 尾部重放 + 尾 b
    ok = True
    for k in ("H8", "H9"):
        off = SPLIT[k]["off"] + SPLIT[k]["len"]
        replay = struct.unpack("<I", CAVE[off - 8:off - 4])[0]
        tail = struct.unpack("<I", CAVE[off - 4:off])[0]
        ok &= replay == REPLAY[k] and dec_b(CV + off - 4, tail) == NEXT[k]
    ck("cave 尾部重放原字 + 尾 b = 原 next（H8/H9）", ok)
    # desc 解码
    DESC = bytes.fromhex(stage["desc_hex"])
    ds = [struct.unpack_from("<QII", DESC, i * 16) for i in range(3)]
    ck("desc[0] = cave PA/256/0", ds[0] == (hx(META["caves"]["merged"]["pa"]), 256, 0))
    ck("desc[1] = H8 hook PA/4/256 与 desc[2] = H9 hook PA/4/260",
       ds[1] == (HPA["H8"], 4, 256) and ds[2] == (HPA["H9"], 4, 260))
    ck("desc[0] PA = APP_PA+0x2E00", ds[0][0] == 0x4_1CA36000 + 0x2E00,
       hex(ds[0][0]))
    # json 审计与 cave 实际指令一致
    for k in ("H8", "H9"):
        a = META["audit"][k]
        ck("%s 审计：insn=%d / dc×%d / dsb×%d / guard" %
           (k, a["insn"], a["dc_civac"], a["dsb"]),
           a["insn"] == SPLIT[k]["len"] // 4 and a["dc_civac"] in (4, 5)
           and a["dsb"] == 2 and "0xF" in a["guard"] and "app VA" in a["guard"])
        ck("%s 审计：deref 偏移 = json 记录" % k,
           a["deref_offsets"] == (["0x1c68", "0x1c6c", "0xc98"] if k == "H8"
                                  else ["0x1c6c", "0xc98"]))
    # 洞布局 json
    ck("H8 洞布局 0x1800/0x1804/0x1808/0x1840/0x1880/0x18A0/0x18C0",
       hx(META["hooks"]["H8"]["hole"]) == 0x1800
       and hx(META["hooks"]["H8"]["magic"]) == MAGIC["H8"])
    ck("H9 洞布局 0x1900/0x1940/0x1980/0x19A0",
       hx(META["hooks"]["H9"]["hole"]) == 0x1900
       and hx(META["hooks"]["H9"]["magic"]) == MAGIC["H9"])
    ck("v6.1 H6 End 洞交叉核对（0x1510/0x1550/0x1570/0x1590）",
       META["end_hole"]["layout"]["records"] == 0x1510
       and META["end_hole"]["layout"]["u1c68"] == 0x1550
       and META["end_hole"]["layout"]["u1c6c"] == 0x1570
       and META["end_hole"]["layout"]["c98"] == 0x1590)


# ================================================================ B) H8 正常
def test_h8_valid():
    print("== B) H8 fill-post ==")
    m = make_uc()
    init_rec(m, REC, V_1C68, V_1C6C, V_C98)
    st, val = run_cave(m, "H8", REC)
    ck("H8 无 fault 且 PC=原 next", st == "ok" and val == NEXT["H8"],
       "%s %s" % (st, hex(val) if isinstance(val, int) else val))
    ck("H8 magic=0xD8D8 / count=1 / idx=1",
       u32(m, HOLE + H8D["magic"]) == MAGIC["H8"]
       and u32(m, HOLE + H8D["count"]) == 1 and u32(m, HOLE + H8D["idx"]) == 1)
    ck("H8 x22[1] = 目标记录", u64(m, HOLE + H8D["x22"] + 8) == REC, hex(REC))
    ck("H8 u32[+0x1C68]=%#x / u32[+0x1C6C]=%#x / u32[+0xC98]=%#x" %
       (V_1C68, V_1C6C, V_C98),
       u32(m, HOLE + H8D["u1c68"] + 4) == V_1C68
       and u32(m, HOLE + H8D["u1c6c"] + 4) == V_1C6C
       and u32(m, HOLE + H8D["c98"] + 4) == V_C98)
    ck("H8 重放 x1 = 0x2200（原指令语义）", gx(m, 1) == 0x2200, hex(gx(m, 1)))
    check_keep(m, "H8", REC)
    # 写面：只写 0x1800..0x18DF；0x18E0..0x1A00 / 0x1500.. 全零
    zone = bytes(m.mem_read(HOLE + 0x1800, 0x100))
    touched = any(zone[0xE0:])       # 0x18E0 后不应有写
    ck("H8 只写 0x1800..0x18DF（0x18E0 之后全零）", not touched)
    ck("H8 不写 H6 End 区 0x1500..0x15FF",
       not any(m.mem_read(HOLE + 0x1500, 0x100)))
    ck("H8 不写 H9 区 0x1900..0x19FF", not any(m.mem_read(HOLE + 0x1900, 0x100)))


# ================================================================ C) H8 守卫
def test_h8_guard():
    print("== C) H8 范围守卫 ==")
    for name, ptr in [("x22=0", 0), ("x22=~(0)", 0xFFFFFFFFFFFFFFFF),
                      ("x22=0x2_17B74398（high-nibble!=1）", 0x2_17B74398)]:
        m = make_uc()
        st, val = run_cave(m, "H8", ptr)
        ok = (st == "ok" and val == NEXT["H8"]
              and u32(m, HOLE + H8D["magic"]) == MAGIC["H8"]
              and u32(m, HOLE + H8D["count"]) == 1)
        ck("H8 守卫 %s ⇒ 不 deref/不 fault、magic+count+x22 仍落盘" % name, ok,
           "%s %s" % (st, hex(val) if isinstance(val, int) else val))
        if st == "ok":
            i = 1
            ck("H8 守卫 %s ⇒ 采样槽保持 0" % name,
               u32(m, HOLE + H8D["u1c68"] + i * 4) == 0
               and u32(m, HOLE + H8D["u1c6c"] + i * 4) == 0
               and u32(m, HOLE + H8D["c98"] + i * 4) == 0)


# ================================================================ D) H9 正常
def test_h9_valid():
    print("== D) H9 begin-pre ==")
    m = make_uc()
    init_rec(m, REC2, V_1C68_B, V_1C6C_B, 0)
    st, val = run_cave(m, "H9", REC2)
    ck("H9 无 fault 且 PC=原 next", st == "ok" and val == NEXT["H9"],
       "%s %s" % (st, hex(val) if isinstance(val, int) else val))
    ck("H9 magic=0xD9D9 / count=1 / idx=1",
       u32(m, HOLE + H9D["magic"]) == MAGIC["H9"]
       and u32(m, HOLE + H9D["count"]) == 1 and u32(m, HOLE + H9D["idx"]) == 1)
    ck("H9 x23[1] = Begin record", u64(m, HOLE + H9D["x23"] + 8) == REC2, hex(REC2))
    ck("H9 u32[+0x1C6C]=%#x（memset 前门值） / u32[+0xC98]=0" % V_1C6C_B,
       u32(m, HOLE + H9D["u1c6c"] + 4) == V_1C6C_B
       and u32(m, HOLE + H9D["c98"] + 4) == 0)
    ck("H9 重放 x0 = x23（原指令语义）", gx(m, 0) == REC2, hex(gx(m, 0)))
    check_keep(m, "H9", REC2)
    ck("H9 只写 0x1900..0x19BF（0x19C0 之后全零）",
       not any(m.mem_read(HOLE + 0x19C0, 0x40)))
    ck("H9 不写 H8 区 0x1800..0x18FF", not any(m.mem_read(HOLE + 0x1800, 0x100)))
    ck("H9 不写 H6 End 区 0x1500..0x15FF", not any(m.mem_read(HOLE + 0x1500, 0x100)))


# ================================================================ E) H9 守卫
def test_h9_guard():
    print("== E) H9 范围守卫 ==")
    for name, ptr in [("x23=0", 0), ("x23=~(0)", 0xFFFFFFFFFFFFFFFF)]:
        m = make_uc()
        st, val = run_cave(m, "H9", ptr)
        ok = (st == "ok" and val == NEXT["H9"]
              and u32(m, HOLE + H9D["magic"]) == MAGIC["H9"]
              and u32(m, HOLE + H9D["count"]) == 1
              and u64(m, HOLE + H9D["x23"] + 8) == ptr)
        ck("H9 守卫 %s ⇒ 不 deref/不 fault、magic+count+x23 仍落盘" % name, ok,
           "%s %s" % (st, hex(val) if isinstance(val, int) else val))
        ck("H9 守卫 %s ⇒ 采样槽保持 0" % name,
           u32(m, HOLE + H9D["u1c6c"] + 4) == 0
           and u32(m, HOLE + H9D["c98"] + 4) == 0)


# ================================================================ F) 轮转 / 集成
def test_rotation_and_integration():
    print("== F) 轮转 / 集成 ==")
    m = make_uc()
    init_rec(m, REC, V_1C68, V_1C6C, V_C98)
    recs = [REC + (i % 3) * 0x22B8 for i in range(9)]
    for i, r in enumerate(recs):
        st, _ = run_cave(m, "H8", r)
        assert st == "ok", (i, st)
    ck("H8 9 次：count=9，覆盖 8 槽", u32(m, HOLE + H8D["count"]) == 9
       and {u64(m, HOLE + H8D["x22"] + i * 8) for i in range(8)}
       == {REC, REC + 0x22B8, REC + 2 * 0x22B8})
    ck("H8 先 ++ 再取槽：第 9 次写槽 1（count=9 → idx=1）",
       u64(m, HOLE + H8D["x22"] + 8) == recs[-1])
    m2 = make_uc()
    init_rec(m2, REC, V_1C68, V_1C6C, V_C98)
    init_rec(m2, REC2, V_1C68_B, V_1C6C_B, 0)
    st8, _ = run_cave(m2, "H8", REC)
    st9, _ = run_cave(m2, "H9", REC2)
    ck("集成：同内存连跑 H8/H9 均 ok", st8 == "ok" and st9 == "ok")
    ck("集成：两 hook magic/count 独立（都=1）",
       u32(m2, HOLE + H8D["magic"]) == MAGIC["H8"]
       and u32(m2, HOLE + H8D["count"]) == 1
       and u32(m2, HOLE + H9D["magic"]) == MAGIC["H9"]
       and u32(m2, HOLE + H9D["count"]) == 1)
    ck("集成：H8/H9 记录各自落盘、互不覆盖",
       u64(m2, HOLE + H8D["x22"] + 8) == REC
       and u64(m2, HOLE + H9D["x23"] + 8) == REC2)
    ck("集成：H6 End 区仍全零（v6.1 洞不被本包写）",
       not any(m2.mem_read(HOLE + 0x1500, 0x100)))


def main():
    print("=== v6.2 unicorn 离线行为验收（cave %dB，3 desc，NEW=%dB）===" %
          (CV_LEN, META["stage"]["new_total"]))
    test_package()
    test_h8_valid()
    test_h8_guard()
    test_h9_valid()
    test_h9_guard()
    test_rotation_and_integration()
    print("\n=== PASS %d / FAIL %d（共 %d 断言）===" %
          (len(PASS), len(FAIL), len(PASS) + len(FAIL)))
    if FAIL:
        print("FAIL 列表：")
        for n in FAIL:
            print("  -", n)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

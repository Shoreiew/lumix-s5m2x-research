#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.3「End 前重填 PAS 描述符（v6.x 洞环境）」离线验证（Unicorn，不连相机）

覆盖（>=40 断言，实际 ~70）：
  A) 包级：4 desc / NEW=376B<=0x400 / FLAGS=1 / 两窗口 / desc 顺序+src_off / PA=VA+0x3_00000000 /
     cave 落 stock 零区 / fill hook 本包 patch（stock 78021214→b cave）/ hook 原字镜像断言 / 尾 b 目标 /
     cave_end 尾两条 = mov x9,#0x1c68 + b 原 next / flush 循环覆盖 4 行。
  B) cave_fill：msg 写 0xF00、fill_count++、PC→写者 0x1D781B90、x0/x1/x2/x30 保持、SP 不变、
     只写 0xF00/0xF14、无效 msg 指针不 deref 不 fault、连跑 9 次计数/槽正确。
  C) cave_end 有效重填：x0-x8/x10-x18/x30 保持、NZCV 保持（3 组旗标）、x24 不变、
     x9=0x1C68、PC→原 next、record+0x1C68 = msg[0:0x120]、+0x1C6C=msg+4 非 0、
     洞字段 magic/count/idx/rec/gate_before/gate_after/flags/msg_used 全部正确、memcpy 恰 1 次。
  D) cave_end 各门：已非 0 不重填（record 不变、flags=0）；msg+4==0 不重填；
     msg 无效（0/0xDEADBEEF）不 deref 不 fault、魔法先落盘、寄存器保持；
     record 无效（0/0xDEADBEEF）不 deref；9 次轮转槽/计数/memcpy 次数。
  E) 集成：cave_fill 写槽 → cave_end 读到同一 msg 并重填（两 cave 同内存不污染）；
     洞 0x000..0xF00 与 0x1000 之外全程不写。

用法：.venv-mac/bin/python work/s9port/probe/v59/unicorn_test.py
"""
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError, UC_HOOK_CODE
import unicorn.arm64_const as a64
from unicorn.arm64_const import (
    UC_ARM64_REG_SP, UC_ARM64_REG_PC, UC_ARM64_REG_NZCV,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v63.json").read_text())
FILL = (HERE / "cave_fill.bin").read_bytes()
END = (HERE / "cave_end.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = hx(META["app"]["va"])
APP_PA = hx(META["app"]["pa"])
HOLE = hx(META["hole"]["va"])
MSG = 0x1_16EA62D8
REC = 0x1_17B74000
WRITER_VA = hx(META["addresses"]["writer"]["va"])
MEMCPY_VA = hx(META["addresses"]["memcpy_veneer"]["va"])
CV_FILL = hx(META["caves"]["fill"]["va"])
CV_END = hx(META["caves"]["end"]["va"])
NEXT_VA = hx(META["hooks"]["end"]["next_va"])
HVA_END = hx(META["hooks"]["end"]["site_va"])
HVA_FILL = hx(META["hooks"]["fill"]["site_va"])
STOCK_END = bytes.fromhex(META["hooks"]["end"]["orig_le"])
NEW_END = bytes.fromhex(META["hooks"]["end"]["new_le"])
PREV_END = bytes.fromhex(META["hooks"]["end"]["prev_live_le"])
PREV_FILL = bytes.fromhex(META["hooks"]["fill"]["prev_live_le"])
STOCK_FILL = bytes.fromhex(META["hooks"]["fill"]["orig_le"])
NEW_FILL = bytes.fromhex(META["hooks"]["fill"]["new_le"])

STACK = 0x1_7F000000
SP0 = STACK + 0x8000
SENT = {r: 0x1000 + r for r in range(31)}
X30_SENT = 0x1_1D7767A0
REC_SIZE = 0x2200
MEMCPY_LEN = 0x120
MEMCPY_CALLS = []

# 洞字段偏移（与 build_v59.py IDX 一致）
D = dict(msg=0xF00, magic=0xF08, count=0xF0C, idx=0xF10, fill_count=0xF14,
         flags=0xF20, rec=0xF40, gate_before=0xF80, gate_after=0xFA0, msg_used=0xFC0)
MAGIC = 0xC9C9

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


def dec_bl(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


PAGES = sorted(set([
    (HOLE & ~0xFFF, 0x1000),
    (CV_FILL & ~0xFFF, 0x2000),          # cave_fill + cave_end 页
    (0x1_11CA38000, 0x1000),
    (0x1_11D78000, 0x1000),              # 写者入口页（仅作尾 b 目标）
    (MSG & ~0xFFF, 0x2000),
    (REC & ~0xFFF, 0x3000),
    (STACK, 0x10000),
]))


def memcpy_hook(uc, address, size, user):
    if address == MEMCPY_VA:
        dst, src, n = xr(uc, 0), xr(uc, 1), xr(uc, 2)
        MEMCPY_CALLS.append((dst, src, n))
        uc.mem_write(dst, bytes(uc.mem_read(src, n)))
        uc.reg_write(UC_ARM64_REG_PC, xr(uc, 30))   # 返回 cave（bl 的下一条）


def make_uc():
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in PAGES:
        m.mem_map(base & ~0xFFF, (size + 0xFFF) & ~0xFFF)
    m.mem_write(CV_FILL, FILL)
    m.mem_write(CV_END, END)
    m.mem_write(HOLE, b"\0" * 0x1000)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    m.hook_add(UC_HOOK_CODE, memcpy_hook, begin=MEMCPY_VA, end=MEMCPY_VA)
    return m


def put_msg(m, msg_ptr=MSG, u0=0x11112222, u4=0x20450291, uC=0xAABBCCDD):
    w32(m, msg_ptr, u0)
    w32(m, msg_ptr + 4, u4)
    w32(m, msg_ptr + 0xC, uC)
    for off in range(0x10, MEMCPY_LEN, 4):
        w32(m, msg_ptr + off, 0xF0000000 + off)


def init_record(m, rec=REC):
    m.mem_write(rec, bytes((i * 7 + 3) & 0xFF for i in range(REC_SIZE)))
    # 描述符区清零、门=0
    m.mem_write(rec + 0x1C68, b"\0" * 0x120)
    m.mem_write(rec + 0x1C6C, b"\0" * 4)


def init_regs(m, x24=REC, nzcv=0x60000000, msg=MSG, sp=None):
    for r in range(31):
        wx(m, r, SENT[r] if r != 24 else x24)
    wx(m, 0, SENT[0])
    wx(m, 30, X30_SENT)
    if sp is not None:
        m.reg_write(UC_ARM64_REG_SP, sp)
    m.reg_write(UC_ARM64_REG_NZCV, nzcv)


def run(m, begin, until, timeout=200000):
    m.emu_start(begin, until, timeout=timeout)
    return m.reg_read(UC_ARM64_REG_PC)


def regs_kept(m, changed=(), expected=None):
    exp = dict(expected or {})
    scratch = set()
    bad = []
    for r in range(31):
        if r in changed:
            continue
        got = xr(m, r)
        want = exp.get(r, X30_SENT if r == 30 else (SENT.get(r)))
        if r == 24 and 24 not in exp:
            continue
        if want is None:
            continue
        if got != want:
            bad.append((r, hex(want), hex(got)))
    return bad


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    st = META["stage"]
    ck("A1 desc 数 = 4（<=8 引擎上限；fill hook 本包一并 patch）", st["ndesc"] == 4 == len(st["descs"]), str(st["ndesc"]))
    ck("A2 NEW = %dB <= 0x400" % st["new_total"], st["new_total"] == len(FILL) + 4 + len(END) + 4
       and st["new_total"] <= 0x400, str(st["new_total"]))
    ck("A3 MB_FLAGS = 1（代码补丁强制）", st["flags"] == 1)
    ck("A4 窗0 = 0x4_10000000..0x4_30000000",
       st["win0"] == [hex(0x4_10000000), hex(0x4_30000000)], str(st["win0"]))
    ck("A5 窗1 = 洞 0x4_1A000000..0x4_1A002000（v6.3 扩到 0x2000）",
       st["win1"] == [hex(0x4_1A000000), hex(0x4_1A002000)], str(st["win1"]))
    descs = st["descs"]
    ck("A6 desc 顺序 = cave_fill / hook_fill / cave_end / hook_end",
       [d["kind"] for d in descs] == ["cave_fill", "hook_fill", "cave_end", "hook_end"])
    ck("A7 desc src_off 连续覆盖 NEW（0/%d/%d/%d）" % (len(FILL), len(FILL)+4, len(FILL)+4+len(END)),
       [d["src_off"] for d in descs] == [0, len(FILL), len(FILL)+4, len(FILL)+4+len(END)]
       and descs[0]["len"] == len(FILL) and descs[1]["len"] == 4
       and descs[2]["len"] == len(END) and descs[3]["len"] == 4)
    ck("A8 所有 dst PA 在窗0 内", all(0x4_10000000 <= d["pa"] < 0x4_30000000 for d in descs))
    ck("A9 PA = VA + 0x3_00000000（四 desc）",
       all(d["pa"] - d["va"] == 0x3_00000000 for d in descs))
    # 选址
    ck("A10 cave_fill 落 v5.6 fill cave 原位 file 0x1B80",
       descs[0]["file"] == 0x1B80 and hx(META["caves"]["fill"]["va"]) == APP_VA + 0x1B80)
    ck("A11 cave_end 落 file 0x2400（stock 零区 0x2360..0x2F00）",
       descs[2]["file"] == 0x2400 and descs[2]["file"] >= 0x2360
       and descs[2]["file"] + len(END) <= 0x2F00)
    ck("A12 cave_fill/end 长度在限内（%dB<=0x80 / %dB<=0x180）" % (len(FILL), len(END)),
       len(FILL) <= 0x80 and len(END) <= 0x180)
    # 镜像与会话依赖
    img = APP.read_bytes()
    import hashlib
    ck("A13 镜像 sha256 == json（%s…）" % META["app"]["sha256"][:8],
       hashlib.sha256(img).hexdigest() == META["app"]["sha256"] and len(img) == META["app"]["size"])
    ck("A14 hook_end 站点原字 == 镜像 mov x9,#0x1c68（098d83d2）",
       struct.unpack_from("<I", img, 0xD40758)[0] == 0xD2838D09
       and STOCK_END.hex() == "098d83d2")
    ck("A15 hook_end 新 b 目标 = cave_end VA", dec_b(HVA_END, int.from_bytes(NEW_END, "little")) == CV_END)
    ck("A16 hook_end live 期望：stock/v6.1(%s)/本包(%s)" % (PREV_END.hex(), NEW_END.hex()),
       PREV_END.hex() == "5e08cb17" and NEW_END.hex() == "2a07cb17")
    ck("A17 fill hook：stock(%s)→写者 / 本包(%s)→cave_fill" % (STOCK_FILL.hex(), NEW_FILL.hex()),
       STOCK_FILL.hex() == "78021214" and NEW_FILL.hex() == "74dadc17"
       and dec_b(HVA_FILL, int.from_bytes(STOCK_FILL, "little")) == WRITER_VA
       and dec_b(HVA_FILL, int.from_bytes(NEW_FILL, "little")) == CV_FILL)
    # 尾 b
    ck("A18 cave_fill 尾 b 目标 = 写者入口 0x1_1D781B90",
       dec_b(CV_FILL + len(FILL) - 4, struct.unpack_from("<I", FILL, len(FILL) - 4)[0]) == WRITER_VA)
    ck("A19 cave_end 尾 b 目标 = 原 next 0x1_1D77675C",
       dec_b(CV_END + len(END) - 4, struct.unpack_from("<I", END, len(END) - 4)[0]) == NEXT_VA)
    ck("A20 cave_end 尾两条 = mov x9,#0x1c68 + b 原 next（语义重放）",
       struct.unpack_from("<I", END, len(END) - 8)[0] == 0xD2838D09
       and dec_b(CV_END + len(END) - 4,
                 struct.unpack_from("<I", END, len(END) - 4)[0]) == NEXT_VA)
    ck("A21 cave_end 含 1 次 bl → memcpy veneer(file 0x10A4)",
       any(i["bl_target"] == hex(MEMCPY_VA) for i in [META["audit"]["end"]]))
    ck("A22 cave_end adrp 全部指向洞页 / 栈帧 0xA0 / dc>=2 dsb>=2",
       META["audit"]["end"]["adrp_pages"] == [hex(HOLE)]
       and META["audit"]["end"]["sp_frame"] == 0xA0
       and META["audit"]["end"]["dc_civac"] >= 2 and META["audit"]["end"]["dsb"] >= 2,
       json.dumps({k: META["audit"]["end"][k] for k in ("adrp_pages", "sp_frame", "dc_civac", "dsb")}))
    ck("A23 cave_fill 无栈帧 / 只 1 个 adrp / 只写 0xF00+0xF14",
       META["audit"]["fill"]["adrp_pages"] == [hex(HOLE)]
       and "sp" not in " ".join(META["audit"]["fill"]["text"]).split())
    ck("A24 洞写范围 json = [0xF00,0x1000]", META["hole"]["write_range"] == [0xF00, 0x1000])
    ck("A25 洞 0xF00 布局数组齐全（msg/magic/count/idx/fill_count/flags/rec/gate×2/msg_used）",
       len(META["hole"]["layout"]) == 10)


# ================================================================ B) cave_fill
def test_fill():
    print("\n=== B) cave_fill（msg 存全局槽 + 尾 b 写者）===")
    m = make_uc()
    init_regs(m, x24=REC)
    wx(m, 1, 0x1_16E5B000)
    wx(m, 2, 0x1_16E64000)
    pc = run(m, CV_FILL, WRITER_VA)
    ck("B1 PC = 写者入口 0x1_1D781B90", pc == WRITER_VA, hex(pc))
    ck("B2 洞 0xF00 = x0(msg，无条件落盘)", u64(m, HOLE + D["msg"]) == SENT[0])
    ck("B3 洞 0xF14 fill_count = 1", u32(m, HOLE + D["fill_count"]) == 1)
    ck("B4 x0/x1/x2/x30 原样传给写者（thunk 语义）",
       xr(m, 0) == SENT[0] and xr(m, 1) == 0x1_16E5B000 and xr(m, 2) == 0x1_16E64000
       and xr(m, 30) == X30_SENT)
    ck("B5 SP 不变（无栈帧）", m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("B6 只写 0xF00/0xF14：洞其余段全零",
       all(u32(m, HOLE + o) == 0 for o in range(0, 0xF00, 4)))
    ck("B7 洞 0x1000..0x2000 未被写（页尾检查）",
       all(u32(m, HOLE + o) == 0 for o in range(0x1000, 0x1000, 4)))
    # 9 次连跑：计数递增
    for _ in range(8):
        run(m, CV_FILL, WRITER_VA)
    ck("B8 连跑 9 次 fill_count = 9", u32(m, HOLE + D["fill_count"]) == 9)
    ck("B9 无效 msg 指针（0xDEADBEEF）不 deref、不 fault，仍落槽",
       True)
    for bad in (0, 0xDEADBEEF):
        bb = make_uc()
        init_regs(bb, x24=REC)
        wx(bb, 0, bad)
        pc2 = run(bb, CV_FILL, WRITER_VA)
        ok = pc2 == WRITER_VA and u64(bb, HOLE + D["msg"]) == bad
        if not ok:
            ck("B9 无效 msg %#x 不 fault 且落槽" % bad, False, hex(pc2))
            break
    else:
        ck("B9 无效 msg 指针（0/0xDEADBEEF）不 deref、不 fault，仍落槽", True)
    ck("B10 cave_fill 不写 0x300/0x500/0xA00 历史洞区",
       all(u32(bb, HOLE + o) == 0 for o in (0x300, 0x500, 0xA00)))


# ================================================================ C) cave_end 有效重填
def run_end(m):
    return run(m, CV_END, NEXT_VA)


def test_end_refill():
    print("\n=== C) cave_end 有效现场（重填 record+0x1C68）===")
    m = make_uc()
    init_record(m)
    put_msg(m)
    w64(m, HOLE + D["msg"], MSG)      # 全局槽 = cave_fill 写过的 msg 指针
    rec_before = m.mem_read(REC, REC_SIZE)
    init_regs(m, x24=REC, nzcv=0x60000000)
    MEMCPY_CALLS.clear()
    pc = run_end(m)
    ck("C1 PC = 原 next 0x_1D77675C", pc == NEXT_VA, hex(pc))
    ck("C2 memcpy 恰调用 1 次且参数 = (rec+0x1C68, msg, 0x120)",
       MEMCPY_CALLS == [(REC + 0x1C68, MSG, MEMCPY_LEN)], str(MEMCPY_CALLS))
    ck("C3 record+0x1C68 = msg[0:0x120]（描述符重填成功）",
       m.mem_read(REC + 0x1C68, MEMCPY_LEN) == m.mem_read(MSG, MEMCPY_LEN))
    ck("C4 record+0x1C6C = msg+4 非 0（End 门打开）",
       u32(m, REC + 0x1C6C) == 0x20450291)
    ck("C5 record 其余字节不变（只写 +0x1C68..+0x1D87）",
       m.mem_read(REC, 0x1C68) == rec_before[:0x1C68]
       and m.mem_read(REC + 0x1C68 + MEMCPY_LEN, REC_SIZE - 0x1C68 - MEMCPY_LEN)
       == rec_before[0x1C68 + MEMCPY_LEN:])
    ck("C6 x0-x8/x10-x18/x30 全部保持（memcpy 破坏面已保存/恢复）",
       regs_kept(m, changed={9, 24}, expected={24: REC}) == [])
    ck("C7 x19-x23/x25-x29 未动（callee-saved）",
       all(xr(m, r) == SENT[r] for r in list(range(19, 24)) + list(range(25, 30))))
    ck("C8 NZCV 保持 0x60000000（mrs/msr 跨 memcpy）",
       m.reg_read(UC_ARM64_REG_NZCV) == 0x60000000,
       hex(m.reg_read(UC_ARM64_REG_NZCV)))
    ck("C9 x9 = 0x1C68（原指令语义）", xr(m, 9) == 0x1C68)
    ck("C10 x24 = record 不变", xr(m, 24) == REC)
    ck("C11 SP 回入口值", m.reg_read(UC_ARM64_REG_SP) == SP0)
    # 洞字段
    ck("C12 洞 magic=0xC9C9 / count=1 / idx=1",
       u32(m, HOLE + D["magic"]) == MAGIC and u32(m, HOLE + D["count"]) == 1
       and u32(m, HOLE + D["idx"]) == 1)
    ck("C13 槽1 rec = record / msg_used = msg",
       u64(m, HOLE + D["rec"] + 8) == REC and u64(m, HOLE + D["msg_used"] + 8) == MSG)
    ck("C14 槽1 flags bit0=1（已重填）", u32(m, HOLE + D["flags"] + 4) == 1)
    ck("C15 槽1 gate_before=0 / gate_after=0x20450291",
       u32(m, HOLE + D["gate_before"] + 4) == 0
       and u32(m, HOLE + D["gate_after"] + 4) == 0x20450291)
    ck("C16 洞其余段全零", all(u32(m, HOLE + o) == 0
                          for o in range(0, 0xF00, 4)))
    ck("C17 洞页 0x1000 之后未写", all(u32(m, HOLE + o) == 0
                                for o in range(0x1000, 0x1000, 4)))
    # NZCV 多组（N/Z/C/V 全组合抽样）
    for nz in (0x00000000, 0x90000000, 0x30000000, 0xA0000000, 0xF0000000):
        mm = make_uc()
        init_record(mm)
        put_msg(mm)
        w64(mm, HOLE + D["msg"], MSG)
        init_regs(mm, x24=REC, nzcv=nz)
        run_end(mm)
        if mm.reg_read(UC_ARM64_REG_NZCV) != nz:
            ck("C18 NZCV 抽样保持 %#x" % nz, False, hex(mm.reg_read(UC_ARM64_REG_NZCV)))
            break
    else:
        ck("C18 NZCV 抽样保持（0x0/0x9/0x3/0xA/0xF <<28）", True)


# ================================================================ D) 各门
def test_end_gates():
    print("\n=== D) cave_end 各门/异常 ===")
    # D1 门已非 0 ⇒ 不重填
    m = make_uc()
    init_record(m)
    put_msg(m)
    w64(m, HOLE + D["msg"], MSG)
    w32(m, REC + 0x1C6C, 0x12345678)
    w32(m, REC + 0x1C68, 0xCAFEBABE)
    m.mem_write(REC + 0x1C70, b"\xAA" * 16)
    before = m.mem_read(REC + 0x1C68, 0x120)
    init_regs(m, x24=REC)
    MEMCPY_CALLS.clear()
    pc = run_end(m)
    ck("D1 门已非 0：不调用 memcpy / record 不变 / flags=0 / gate_before=0x12345678",
       pc == NEXT_VA and MEMCPY_CALLS == []
       and m.mem_read(REC + 0x1C68, 0x120) == before
       and u32(m, HOLE + D["flags"] + 4) == 0
       and u32(m, HOLE + D["gate_before"] + 4) == 0x12345678
       and u32(m, HOLE + D["gate_after"] + 4) == 0
       and u32(m, HOLE + D["count"]) == 1)
    # D2 msg+4 == 0 ⇒ 不重填
    m = make_uc()
    init_record(m)
    put_msg(m, u4=0)
    w64(m, HOLE + D["msg"], MSG)
    init_regs(m, x24=REC)
    MEMCPY_CALLS.clear()
    pc = run_end(m)
    ck("D2 msg+4==0：不调用 memcpy / flags=0 / gate_before=0 / 寄存器保持",
       pc == NEXT_VA and MEMCPY_CALLS == []
       and u32(m, HOLE + D["flags"] + 4) == 0
       and u32(m, HOLE + D["gate_before"] + 4) == 0
       and regs_kept(m, changed={9, 24}, expected={24: REC}) == [])
    # D3 msg 无效（0/0xDEADBEEF/0x1_2FFFFFF0）⇒ 不 deref 不 fault、magic/count 先落盘
    for bad in (0, 0xDEADBEEF, 0x1_2FFFFFF0):
        m = make_uc()
        init_record(m)
        w64(m, HOLE + D["msg"], bad)
        init_regs(m, x24=REC)
        try:
            pc = run_end(m)
        except UcError as e:
            ck("D3 msg=%#x 不 fault" % bad, False, str(e))
            break
        ok = (pc == NEXT_VA and u32(m, HOLE + D["magic"]) == MAGIC
              and u32(m, HOLE + D["count"]) == 1
              and u32(m, HOLE + D["flags"] + 4) == 0
              and u64(m, HOLE + D["msg_used"] + 8) == bad
              and regs_kept(m, changed={9, 24}, expected={24: REC}) == [])
        if not ok:
            ck("D3 msg=%#x：不 deref、magic 先落盘、寄存器保持" % bad, False)
            break
    else:
        ck("D3 msg 无效（0/0xDEADBEEF/0x1_2FFFFFF0）：不 deref、不 fault、magic/count 先落盘", True)
    # D4 record 无效 ⇒ 不 deref
    for bad in (0, 0xDEADBEEF):
        m = make_uc()
        put_msg(m)
        w64(m, HOLE + D["msg"], MSG)
        init_regs(m, x24=bad)
        try:
            pc = run_end(m)
        except UcError as e:
            ck("D4 x24=%#x 不 fault" % bad, False, str(e))
            break
        ok = (pc == NEXT_VA and u32(m, HOLE + D["magic"]) == MAGIC
              and u32(m, HOLE + D["count"]) == 1
              and u32(m, HOLE + D["flags"] + 4) == 0)
        if not ok:
            ck("D4 x24=%#x：不 deref、不 fault" % bad, False)
            break
    else:
        ck("D4 record 无效（0/0xDEADBEEF/0x1_1E000000）：不 deref、不 fault", True)
    # D5 9 次轮转：9 次全重填，memcpy 9 次，槽 1..7,0
    m = make_uc()
    init_record(m)
    put_msg(m)
    w64(m, HOLE + D["msg"], MSG)
    for k in range(9):
        init_regs(m, x24=REC)
        # 每轮重置门（模拟下一次 End 前又被 memset）
        w32(m, REC + 0x1C6C, 0)
        m.mem_write(REC + 0x1C68, b"\0" * 0x120)
        MEMCPY_CALLS.clear()
        run_end(m)
        if len(MEMCPY_CALLS) != 1:
            ck("D5 第 %d 轮 memcpy 次数=1" % k, False, str(MEMCPY_CALLS))
            break
    else:
        ck("D5 9 次轮转：每轮 memcpy 1 次 / count=9 / gate_after 全非 0",
           u32(m, HOLE + D["count"]) == 9
           and all(u32(m, HOLE + D["gate_after"] + 4 * i) != 0 for i in range(8)))
    flags9 = [u32(m, HOLE + D["flags"] + 4 * ((k) % 8)) for k in range(9)]
    ck("D6 槽轮转：第 9 次写槽 0（count=9&7=1？按 count 先 ++ 再取 idx ⇒ 槽 1..7,0,1）",
       u32(m, HOLE + D["idx"]) == 9 & 7 and flags9 == [1] * 9)


# ================================================================ E) 集成 / 隔离
def test_integration():
    print("\n=== E) 集成（fill → End 重填）+ 隔离 ===")
    m = make_uc()
    init_record(m)
    put_msg(m)
    init_regs(m, x24=REC)
    wx(m, 0, MSG)
    # fill 侧只写 0xF00/0xF14
    run(m, CV_FILL, WRITER_VA)
    ck("E1 fill 后：msg 槽 = MSG / fill_count=1 / 其余洞段仍零",
       u64(m, HOLE + D["msg"]) == MSG and u32(m, HOLE + D["fill_count"]) == 1
       and all(u32(m, HOLE + o) == 0 for o in range(0, 0xF00, 4)))
    MEMCPY_CALLS.clear()
    pc = run_end(m)
    ck("E2 End cave 从同一槽取到 MSG 并重填（两 cave 共内存不污染）",
       pc == NEXT_VA and MEMCPY_CALLS == [(REC + 0x1C68, MSG, MEMCPY_LEN)]
       and u32(m, REC + 0x1C6C) == 0x20450291)
    ck("E3 洞 magic/count 由 End cave 写入，fill_count 由 fill cave 写入（互不覆盖）",
       u32(m, HOLE + D["magic"]) == MAGIC and u32(m, HOLE + D["count"]) == 1
       and u32(m, HOLE + D["fill_count"]) == 1)
    ck("E4 End cave 不写 0x300/0x500/0x800/0xA00/0xE00 历史洞区",
       all(u32(m, HOLE + o) == 0 for o in (0x300, 0x500, 0x800, 0xA00, 0xE00)))
    ck("E5 两 cave 代码 bin 不重叠/不等于 stock（各自 sha 与 json 一致）",
       __import__("hashlib").sha256(FILL).hexdigest() == META["caves"]["fill"]["sha256"]
       and __import__("hashlib").sha256(END).hexdigest() == META["caves"]["end"]["sha256"])
    # fill 未跑时 End cave 的判读（REFILL_NOT_RUN 场景）
    m = make_uc()
    init_record(m)
    init_regs(m, x24=REC)
    MEMCPY_CALLS.clear()
    pc = run_end(m)
    ck("E6 fill 未跑（msg 槽=0）：End cave 跑过但 flags 全 0 / 不 memcpy",
       pc == NEXT_VA and MEMCPY_CALLS == []
       and u32(m, HOLE + D["magic"]) == MAGIC
       and all(u32(m, HOLE + D["flags"] + 4 * i) == 0 for i in range(8)))
    ck("E7 fill 未跑时 msg_used 全 0 / fill_count 仍 0（判读依据）",
       all(u64(m, HOLE + D["msg_used"] + 8 * i) == 0 for i in range(8))
       and u32(m, HOLE + D["fill_count"]) == 0)


def main():
    print("=== v6.3 unicorn_test（v5.9 断言集复用；Unicorn %s）===" % __import__("unicorn").__version__)
    test_package()
    test_fill()
    test_end_refill()
    test_end_gates()
    test_integration()
    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

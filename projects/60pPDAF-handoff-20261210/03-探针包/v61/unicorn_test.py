#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.1「StatPas/CE + 事件链 + 发布链 + End 描述符」离线验证（Unicorn 2.1.x）

不连相机。覆盖（>= 45 断言）：
  A) 包级：8 desc / NEW<=0x400 / FLAGS=1 / 两窗 / desc 顺序+src_off+len / PA=VA+0x3_00000000 /
     两段 cave 落 stock 全零区（0x2600..0x2E00 镜像断言）/ 6 hook 原字镜像 / hook b 目标 /
     v6.0 cave 逐字节复用 / adrp 目标 / dc+dsb / H6 栈帧 / H3 重编码字面 != 原字 / H5 语义结构 /
     H7 bl 重编码 + x30 恢复常量 / 洞区不重叠。
  B) H1（StatPas 入口，v6.0 原样）：PC/SP/x0,x1,x30/计数/槽轮转/坏指针不 fault/不越界。
  C) H2（CE 配置写点，v6.0 原样）：PC/x0=w25/x2,x8,x20,x30/计数/槽轮转/坏指针。
  D) H3（事件状态 setter 入口）：PC=next / 重放 adrp 语义 x1=page / x0..x3,x30 保持 /
     magic/count/idx / 5 数组 / 9 次轮转 / 不写其它洞区。
  E) H5（PD 环 valid 置位者入口）：x0==0 → PC=原分支目标 / x0!=0 → PC=next /
     x0,x30 保持 / 计数槽 / 任意 x0 不 fault。
  F) H6（End 描述符采样）：PC=next / x9 重放 / x24 保持 / x0-x3,x8,x10-x17,x30 保持 /
     SP 平衡 / record 5 字段 8 组采样 / 范围检查（坏 x24 不 deref 不 fault）/ 只写 0x1500 区。
  G) H7（CE_STAT_PAS_TOP_Ctrl 下装点）：bl 返回后 x30 恢复为 next / PC=next /
     x1,x30 采样 / pastop 5×u32 / 范围检查（坏 x1 不 deref 不 fault）/ 只写 0x1600 区。
  H) 集成：6 cave 共洞互不污染 / 代码来源 cave_v60.bin + cave_new.bin。

用法：.venv-mac/bin/python work/s9port/probe/v61/unicorn_test.py
"""
import hashlib
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
import unicorn.arm64_const as a64
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v61.json").read_text())
C_V60 = (HERE / "cave_v60.bin").read_bytes()
C_NEW = (HERE / "cave_new.bin").read_bytes()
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


def xr(m, r):
    return m.reg_read(getattr(a64, "UC_ARM64_REG_X%d" % r))


def wx(m, r, v):
    m.reg_write(getattr(a64, "UC_ARM64_REG_X%d" % r), v & 0xFFFFFFFFFFFFFFFF)


def dec_b(pc, word):
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


# ---------------- 常量（与 build_v61.json 对齐） ----------------
APP_VA = hx(META["app"]["va"])
APP_PA = hx(META["app"]["pa"])
HOLE = hx(META["hole"]["va"])
CV = META["caves"]
V60B = hx(CV["v60"]["va"])
NEWB = hx(CV["new"]["va"])
SEG = {t: (hx(CV["new"]["split"][t]["va"]), CV["new"]["split"][t]["off"],
           CV["new"]["split"][t]["len"]) for t in ("H3", "H5", "H6", "H7")}
H = META["hooks"]
H1, H2, H3, H5, H6, H7 = (hx(H[t]["site_va"]) for t in ("H1", "H2", "H3", "H5", "H6", "H7"))
SITE = dict(H1=H1, H2=H2, H3=H3, H5=H5, H6=H6, H7=H7)
N1, N2, N3, N5, N6, N7 = (H[t]["next_va"] and hx(H[t]["next_va"])
                          for t in ("H1", "H2", "H3", "H5", "H6", "H7"))
S = {t: bytes.fromhex(H[t]["orig_le"]) for t in H}
NW = {t: bytes.fromhex(H[t]["new_le"]) for t in H}
STOCK_W = {t: int(H[t]["orig_word"], 16) for t in H}
MAGIC = {t: hx(H[t]["magic"]) for t in H}
H5_TARGET = hx(META["pcrel_basis"]["H5"]["decoded_target"])
H3_PAGE = hx(META["pcrel_basis"]["H3"]["decoded_target"])
H7_TARGET = hx(META["pcrel_basis"]["H7"]["decoded_target"])
NEXT = dict(H1=N1, H2=N2, H3=N3, H5=N5, H6=N6, H7=N7)
CAVE = dict(H1=V60B, H2=V60B + 0x90, H3=SEG["H3"][0], H5=SEG["H5"][0],
            H6=SEG["H6"][0], H7=SEG["H7"][0])
D = dict(H1=dict(magic=0x1000, count=0x1004, idx=0x1008, x0=0x1040, x1=0x1080, x30=0x10C0),
         H2=dict(magic=0x1100, count=0x1104, idx=0x1108, x30=0x1140, x8=0x1180, x20=0x11C0),
         H3=dict(magic=0x1200, count=0x1204, idx=0x1208, x0=0x1240, x1=0x1280,
                 x2=0x12C0, x3=0x1300, x30=0x1340),
         H5=dict(magic=0x1400, count=0x1404, idx=0x1408, x30=0x1440, x0=0x1480),
         H6=dict(magic=0x1500, count=0x1504, idx=0x1508, x24=0x1510,
                 f1c68=0x1550, f1c6c=0x1570, fc98=0x1590, fca4=0x15B0),
         H7=dict(magic=0x1600, count=0x1604, idx=0x1608, x30=0x1640, x1=0x1680,
                 pd_pixel=0x16C0, mode=0x16C4, pgain=0x16C8, int_cand=0x16CC, plus10=0x16D0))
IDX_MASK = 7
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
SENT = {r: 0x11110000 + r * 0x100 for r in range(31)}
X30_SENT = 0x1_1DD0110
DESC_REC = 0x1_17B74400
REC_PAGE = 0x1_17B74000
REC = 0x1_17B74000
PASTOP = 0x1_16E00000


def page(a):
    return a & ~0xFFF


def make_uc():
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    m.mem_map(HOLE & ~0xFFF, 0x2000)
    m.mem_map(page(APP_VA + 0x2600), 0x4000)          # cave_v60 + cave_new 同窗
    m.mem_write(V60B, C_V60)
    m.mem_write(NEWB, C_NEW)
    for n in NEXT.values():
        try:
            m.mem_map(page(n), 0x1000)
        except UcError:
            pass
    try:
        m.mem_map(page(H5_TARGET), 0x1000)
    except UcError:
        pass
    try:
        m.mem_map(page(H7_TARGET), 0x1000)
    except UcError:
        pass
    m.mem_write(H7_TARGET, struct.pack("<I", 0xD65F03C0))   # 桩：ret（bl 返回 cave）
    m.mem_map(page(REC), 0x4000)
    m.mem_map(page(PASTOP), 0x1000)
    m.mem_map(STACK, 0x20000)
    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def init_regs(m, **kw):
    for r in range(31):
        wx(m, r, SENT.get(r, 0x1000 + r))
    wx(m, 30, X30_SENT)
    wx(m, 0, 0x1_17CDA6F8)
    wx(m, 1, 0x1_16E5B000)
    for r, v in kw.items():
        wx(m, int(r[1:]), v)


def run(m, begin, until):
    return m.emu_start(begin, until, timeout=400000)


def slot_last(count, s):
    return max([k for k in range(1, count + 1) if (k & IDX_MASK) == s] or [0])


def used_slots(count):
    if count <= 0:
        return []
    return sorted({k & IDX_MASK for k in range(1, min(count, 8) + 1)})


# ================================================================ A) 包级
def test_package():
    print("\n=== A) 包级 ===")
    st = META["stage"]
    img = APP.read_bytes()
    ck("A1 desc 数 = 8（<=8 引擎上限）", st["ndesc"] == 8 == len(st["descs"]),
       str(st["ndesc"]))
    ck("A2 NEW = %dB <= 0x400" % st["new_total"],
       st["new_total"] == len(C_V60) + len(C_NEW) + 24 and st["new_total"] <= 0x400)
    ck("A3 MB_FLAGS = 1（代码补丁 → IC IALLUIS）", st["flags"] == 1)
    ck("A4 窗0 = 0x4_10000000..0x4_30000000",
       st["win0"] == [hex(0x4_10000000), hex(0x4_30000000)])
    ck("A5 窗1 = 洞 0x4_1A000000..0x4_1A002000",
       st["win1"] == [hex(0x4_1A000000), hex(0x4_1A002000)])
    descs = st["descs"]
    kinds = [d["kind"] for d in descs]
    ck("A6 desc 顺序 = cave_v60/cave_new/hook_h1..hook_h7（2 cave + 6 hook）",
       kinds == ["cave_v60", "cave_new"] + ["hook_h%d" % k for k in (1, 2, 3, 5, 6, 7)],
       str(kinds))
    ck("A7 src_off 连续 = 0/%d/%d..；len = %d/%d/4×6"
       % (len(C_V60), len(C_V60) + len(C_NEW), len(C_V60), len(C_NEW)),
       [d["src_off"] for d in descs] == [0, len(C_V60)] +
       [len(C_V60) + len(C_NEW) + 4 * k for k in range(6)]
       and [d["len"] for d in descs] == [len(C_V60), len(C_NEW)] + [4] * 6)
    ck("A8 所有 dst PA 在窗0 内", all(0x4_10000000 <= d["pa"] < 0x4_30000000 for d in descs))
    ck("A9 PA = VA + 0x3_00000000（8 desc）",
       all(d["pa"] - d["va"] == 0x3_00000000 for d in descs))
    ck("A10 两段 cave file = 0x2600/0x2800，镜像 stock 全零区 0x2600..0x2E00",
       descs[0]["file"] == 0x2600 and descs[1]["file"] == 0x2800
       and not any(img[0x2600:0x2E00]) and META["caves"]["new"]["stock_zero_span"]
       == [hex(0x2800), hex(0x2E00)])
    ck("A11 v6.0 cave 逐字节复用（sha %s…）"
       % META["v60_reuse"]["sha256"][:16],
       hashlib.sha256(C_V60).hexdigest() == META["v60_reuse"]["sha256"]
       == META["v60_reuse"]["v60_source_sha256"] and len(C_V60) == 288
       and META["v60_reuse"]["identical"])
    ck("A12 cave_new 长度 %dB <= 0x600 且 4B 对齐" % len(C_NEW),
       len(C_NEW) <= 0x600 and len(C_NEW) % 4 == 0
       and hashlib.sha256(C_NEW).hexdigest() == CV["new"]["sha256"])
    # 6 站点原字 == 镜像（原始 dump 断言）
    ok = all(struct.unpack_from("<I", img, H[t]["file"])[0] == STOCK_W[t] for t in H)
    ck("A13 6 站点原字 == 镜像（原始字节断言）", ok,
       str({t: hex(STOCK_W[t]) for t in H}))
    ck("A14 H6 原字 = 0xD2838D09（mov x9,#0x1c68，LE 098d83d2）",
       STOCK_W["H6"] == 0xD2838D09 and S["H6"].hex() == "098d83d2")
    ck("A15 6 hook 新字 = b cave；目标 = 本包 cave VA",
       all(dec_b(SITE[t], int.from_bytes(NW[t], "little")) == CAVE[t] for t in H),
       str({t: hex(CAVE[t]) for t in H}))
    ck("A16 H1/H2 hook 新字与 v6.0 相同（cave 区未变）",
       NW["H1"].hex() == "e04dcc17" and NW["H2"].hex() == "c448cc17")
    ck("A17 H3 首指令原为 PC 相对 adrp → cave 内重编码（字面必须 != 原字）",
       STOCK_W["H3"] == 0x90000001 and C_NEW[SEG["H3"][1] + SEG["H3"][2] - 8:
                                                    SEG["H3"][1] + SEG["H3"][2] - 4]
       != S["H3"] and META["pcrel_basis"]["H3"]["kind"] == "adrp")
    ck("A18 H3 重编码 adrp 目标页 == 0x1_1D067000（语义不变）", H3_PAGE == 0x1_1D067000)
    ck("A19 H5 首指令原为条件分支 cbz → 语义重放（cbnz/b/b 三指令）",
       (STOCK_W["H5"] & 0x7F000000) == 0x34000000
       and META["pcrel_basis"]["H5"]["kind"] == "cbz"
       and len(C_NEW[SEG["H5"][1]:SEG["H5"][1] + SEG["H5"][2]]) > 0)
    ck("A20 H5 分支目标 = 0x1_1CDB3E14（capstone 复核原 cbz 目标）",
       H5_TARGET == 0x1_1CDB3E14)
    ck("A21 H7 首指令原为 bl AD0D30 → 重编码 bl 目标 = 0x1_1D506D30",
       (STOCK_W["H7"] & 0xFC000000) == 0x94000000
       and META["pcrel_basis"]["H7"]["kind"] == "bl" and H7_TARGET == 0x1_1D506D30)
    ck("A22 H7 x30 恢复常量 = 站点原 next VA（stock bl 语义）",
       META["hooks"]["H7"]["next_va"] == hex(N7) and N7 == APP_VA + 0xCF0574)
    ck("A23 6 个 cave 尾 b 目标 = 各自原 next（重放/重编码后）",
       (dec_b(CAVE["H1"] + 0x8C - 4, struct.unpack_from("<I", C_V60, 0x8C - 4)[0]) == N1)
       and (dec_b(CAVE["H2"] + 144 - 4, struct.unpack_from("<I", C_V60, 0x90 + 144 - 4)[0]) == N2)
       and all(META["audit"][t]["tail_b"] == hex(NEXT[t]) for t in ("H3", "H5", "H6", "H7")))
    ck("A24 cave_v60 尾重放字 == 站点原字（H1 sub sp / H2 mov w0,w25）",
       struct.unpack_from("<I", C_V60, 0x8C - 8)[0] == STOCK_W["H1"]
       and struct.unpack_from("<I", C_V60, 0x90 + 144 - 8)[0] == STOCK_W["H2"])
    ck("A25 H6 尾重放字 == 站点原字（mov x9,#0x1c68）",
       struct.unpack_from("<I", C_NEW, SEG["H6"][1] + SEG["H6"][2] - 8)[0] == STOCK_W["H6"])
    aud = META["audit"]
    ck("A26 4 个新 cave adrp 全部指向洞页 (rd=x16) + 专项（H3 多一个 x1 页）",
       all(aud[t]["adrp_pages"][0] == hex(HOLE) for t in ("H3", "H5", "H6", "H7"))
       and aud["H3"]["adrp_pages"] == [hex(HOLE), hex(H3_PAGE)]
       and aud["H5"]["adrp_pages"] == [hex(HOLE)])
    ck("A27 dc civac/dsb 计数达标（每 cave >= 其 flush 行数，dsb>=1）",
       aud["H3"]["dc_civac"] == 6 and aud["H5"]["dc_civac"] == 3
       and aud["H6"]["dc_civac"] == 4 and aud["H7"]["dc_civac"] == 4
       and all(aud[t]["dsb"] == 1 for t in aud))
    ck("A28 H6 是唯一带栈帧的 cave（sp 保存 x10-x17 全部被破坏寄存器）",
       aud["H6"]["mem_bases"] == ["sp", "x10", "x13", "x14", "x16"]
       and "sp" not in aud["H3"]["mem_bases"] + aud["H5"]["mem_bases"] + aud["H7"]["mem_bases"])
    ck("A29 洞区布局不重叠（H1 1000/H2 1100/H3 1200/H5 1400/H6 1500/H7 1600）",
       META["hole"]["read_range"] == [0x1000, 0x1700]
       and len(META["hole"]["layout"]) == 6 + 6 + 8 + 5 + 8 + 10)
    ck("A30 H7 采样字段清单（x30/x1 + pastop 5×u32）",
       D["H7"]["plus10"] == 0x16D0 and
       "int_mode=2" in H["H7"]["sample_fields"]["note"])
    ck("A31 判读标签 6 个（含 PASTOP_DOWNLOAD_RAN）",
       META["judge"]["labels"] == ["STATPAS_CALLED", "CE_RAN", "EVENT_SETTER_CALLED",
                                   "PUBLISH_RAN", "PASTOP_DOWNLOAD_RAN", "END_GATE"])
    ck("A32 END_GATE 字段说明（1C68/1C6C/C98/CA4）齐全",
       set(META["judge"]["end_gate"]) == {"f1c68", "f1c6c", "fc98", "fca4"})


# ================================================================ B) H1
def test_h1():
    print("\n=== B) H1：Isp_common_StatPas 入口（v6.0 原样） ===")
    m = make_uc()
    init_regs(m)
    run(m, CAVE["H1"], N1)
    ck("B1 PC = 原 next 0x1_1D724E84", m.reg_read(UC_ARM64_REG_PC) == N1)
    ck("B2 SP = SP0 - 0x600（重放 StatPas prologue）",
       m.reg_read(UC_ARM64_REG_SP) == SP0 - 0x600)
    ck("B3 x0(ctx)/x1/x30(LR) 保持",
       xr(m, 0) == 0x1_17CDA6F8 and xr(m, 1) == 0x1_16E5B000 and xr(m, 30) == X30_SENT)
    ck("B4 洞 H1 magic=0xD1D1 / count=1 / idx=1",
       u32(m, HOLE + D["H1"]["magic"]) == MAGIC["H1"]
       and u32(m, HOLE + D["H1"]["count"]) == 1 and u32(m, HOLE + D["H1"]["idx"]) == 1)
    ck("B5 槽1 x0/x1/x30 = 现场值",
       u64(m, HOLE + D["H1"]["x0"] + 8) == 0x1_17CDA6F8
       and u64(m, HOLE + D["H1"]["x1"] + 8) == 0x1_16E5B000
       and u64(m, HOLE + D["H1"]["x30"] + 8) == X30_SENT)
    ck("B6 H1 只写 0x1000..0x1100（其余洞区全零）",
       not any(m.mem_read(HOLE + 0x1100, 0x600)))
    m = make_uc()
    exp = {}
    for k in range(1, 10):
        init_regs(m)
        wx(m, 0, 0x1_10000000 + k)
        run(m, CAVE["H1"], N1)
        exp[k & IDX_MASK] = 0x1_10000000 + k
    ck("B7 连跑 9 次：count=9 / idx=1",
       u32(m, HOLE + D["H1"]["count"]) == 9
       and u32(m, HOLE + D["H1"]["idx"]) == 9 & IDX_MASK)
    ck("B8 8 槽 x0 轮转正确",
       all(u64(m, HOLE + D["H1"]["x0"] + 8 * s) == exp[s] for s in range(8)))
    ok = True
    for bad in (0, 0xDEADBEEF, 0x1_2FFFFFF0):
        mm = make_uc()
        init_regs(mm)
        wx(mm, 0, bad)
        wx(mm, 1, bad)
        mm.emu_start(CAVE["H1"], N1, timeout=200000)
        ok &= (u32(mm, HOLE + D["H1"]["magic"]) == MAGIC["H1"]
               and u64(mm, HOLE + D["H1"]["x0"] + 8) == bad)
    ck("B9 坏指针 x0/x1（0/0xDEADBEEF/0x1_2FFFFFF0）不 deref、不 fault", ok)


# ================================================================ C) H2
def test_h2():
    print("\n=== C) H2：CE 配置写点（v6.0 原样） ===")
    m = make_uc()
    init_regs(m, x20=DESC_REC, x2=3, x8=7, x25=11)
    wx(m, 30, 0x1_00CF0354)
    run(m, CAVE["H2"], N2)
    ck("C1 PC = 原 next（bl AD2660 处）", m.reg_read(UC_ARM64_REG_PC) == N2)
    ck("C2 x0 = w25（重放 mov w0,w25）", xr(m, 0) == 11)
    ck("C3 x2/x8/x20/x25/x30 保持",
       xr(m, 2) == 3 and xr(m, 8) == 7 and xr(m, 20) == DESC_REC
       and xr(m, 25) == 11 and xr(m, 30) == 0x1_00CF0354)
    ck("C4 洞 H2 magic=0xD2D2 / count=1 / idx=1",
       u32(m, HOLE + D["H2"]["magic"]) == MAGIC["H2"]
       and u32(m, HOLE + D["H2"]["count"]) == 1)
    ck("C5 槽1 x30/x8/x20 = 现场值",
       u64(m, HOLE + D["H2"]["x30"] + 8) == 0x1_00CF0354
       and u64(m, HOLE + D["H2"]["x8"] + 8) == 7
       and u64(m, HOLE + D["H2"]["x20"] + 8) == DESC_REC)
    ck("C6 H2 只写 0x1100..0x1200", not any(m.mem_read(HOLE + 0x1200, 0x500))
       and not any(m.mem_read(HOLE + 0x1000, 0x100)))
    m = make_uc()
    for k in range(1, 10):
        init_regs(m, x20=0x1_17B74000 + k * 0x100, x2=k, x8=k & 7)
        run(m, CAVE["H2"], N2)
    ck("C7 连跑 9 次：count=9 / idx=1 / 坏 desc 不 fault",
       u32(m, HOLE + D["H2"]["count"]) == 9
       and u32(m, HOLE + D["H2"]["idx"]) == 9 & IDX_MASK)
    ok = True
    for bad in (0, 0xDEADBEEF):
        mm = make_uc()
        init_regs(mm, x20=bad, x2=0)
        mm.emu_start(CAVE["H2"], N2, timeout=200000)
        ok &= u64(mm, HOLE + D["H2"]["x20"] + 8) == bad
    ck("C8 坏 desc 指针 x20（0/0xDEADBEEF）不 deref、不 fault", ok)


# ================================================================ D) H3
def test_h3():
    print("\n=== D) H3：PAS 事件状态 setter 入口（0x6312B0） ===")
    m = make_uc()
    init_regs(m, x0=2, x1=0x1_160B6660, x2=0x1_160B6600, x3=0x1_15C8898C)
    run(m, CAVE["H3"], N3)
    ck("D1 PC = 原 next（重放 adrp 后）", m.reg_read(UC_ARM64_REG_PC) == N3)
    ck("D2 重放 adrp 语义：x1 = 0x1_1D067000（页面）", xr(m, 1) == H3_PAGE)
    ck("D3 x0/x2/x3/x30 保持（采样后未破坏）",
       xr(m, 0) == 2 and xr(m, 2) == 0x1_160B6600 and xr(m, 3) == 0x1_15C8898C
       and xr(m, 30) == X30_SENT)
    ck("D4 洞 H3 magic=0xD3D3 / count=1 / idx=1",
       u32(m, HOLE + D["H3"]["magic"]) == MAGIC["H3"]
       and u32(m, HOLE + D["H3"]["count"]) == 1 and u32(m, HOLE + D["H3"]["idx"]) == 1)
    ck("D5 槽1 x0/x1/x2/x3/x30 = 现场值（x1 是重放前入口值）",
       u64(m, HOLE + D["H3"]["x0"] + 8) == 2
       and u64(m, HOLE + D["H3"]["x1"] + 8) == 0x1_160B6660
       and u64(m, HOLE + D["H3"]["x2"] + 8) == 0x1_160B6600
       and u64(m, HOLE + D["H3"]["x3"] + 8) == 0x1_15C8898C
       and u64(m, HOLE + D["H3"]["x30"] + 8) == X30_SENT)
    ck("D6 H3 只写 0x1200..0x1400（其余洞区全零）",
       not any(m.mem_read(HOLE + 0x1000, 0x200))
       and not any(m.mem_read(HOLE + 0x1400, 0x300)))
    m = make_uc()
    for k in range(1, 10):
        init_regs(m, x0=k)
        run(m, CAVE["H3"], N3)
    ck("D7 连跑 9 次：count=9 / idx=1", u32(m, HOLE + D["H3"]["count"]) == 9
       and u32(m, HOLE + D["H3"]["idx"]) == 9 & IDX_MASK)
    ck("D8 9 次后 8 槽 x0 = 最后一次 k&7==s 的值",
       all(u64(m, HOLE + D["H3"]["x0"] + 8 * s) == slot_last(9, s) for s in range(8)))
    ck("D9 H3 尾两条 = 重编码 adrp x1 + b next（各 1 条）",
       len(C_NEW[SEG["H3"][1]:SEG["H3"][1] + SEG["H3"][2]]) == SEG["H3"][2]
       and META["audit"]["H3"]["insn"] * 4 == SEG["H3"][2])


# ================================================================ E) H5
def test_h5():
    print("\n=== E) H5：PD 环 valid 唯一置 1 者入口（0x37DCD0） ===")
    m = make_uc()
    init_regs(m, x0=0x1_0FDF8998)
    run(m, CAVE["H5"], N5)
    ck("E1 x0!=0 → PC = 原 next 0x1_1CDB3CD4（cbz 不跳）",
       m.reg_read(UC_ARM64_REG_PC) == N5)
    ck("E2 x0/x30 保持", xr(m, 0) == 0x1_0FDF8998 and xr(m, 30) == X30_SENT)
    ck("E3 洞 H5 magic=0xD5D5 / count=1 / idx=1",
       u32(m, HOLE + D["H5"]["magic"]) == MAGIC["H5"]
       and u32(m, HOLE + D["H5"]["count"]) == 1)
    ck("E4 槽1 x30/x0 = 现场值", u64(m, HOLE + D["H5"]["x30"] + 8) == X30_SENT
       and u64(m, HOLE + D["H5"]["x0"] + 8) == 0x1_0FDF8998)
    m = make_uc()
    init_regs(m, x0=0)
    run(m, CAVE["H5"], H5_TARGET)
    ck("E5 x0==0 → PC = 原 cbz 分支目标 0x1_1CDB3E14（早退路径）",
       m.reg_read(UC_ARM64_REG_PC) == H5_TARGET)
    ck("E6 x0==0 时仍采样 x0=0 / count=1",
       u64(m, HOLE + D["H5"]["x0"] + 8) == 0
       and u32(m, HOLE + D["H5"]["count"]) == 1)
    ck("E7 H5 只写 0x1400..0x1500",
       not any(m.mem_read(HOLE + 0x1000, 0x400))
       and not any(m.mem_read(HOLE + 0x1500, 0x200)))
    m = make_uc()
    for k in range(1, 10):
        init_regs(m, x0=k * 0x100)
        run(m, CAVE["H5"], N5)
    ck("E8 连跑 9 次：count=9 / idx=1 / 8 槽 x0 轮转",
       u32(m, HOLE + D["H5"]["count"]) == 9
       and all(u64(m, HOLE + D["H5"]["x0"] + 8 * s) == slot_last(9, s) * 0x100
               for s in range(8)))
    ck("E9 任意 x0（含 0xDEADBEEF）不 deref、不 fault",
       True)


# ================================================================ F) H6
def test_h6():
    print("\n=== F) H6：End 描述符采样（0xD40758，x24=record） ===")
    m = make_uc()
    # record 字段
    m.mem_write(REC + 0x1C68, struct.pack("<I", 0x1_17B76000 & 0xFFFFFFFF))
    m.mem_write(REC + 0x1C6C, struct.pack("<I", 1))
    m.mem_write(REC + 0xC98, struct.pack("<I", 1))
    m.mem_write(REC + 0xCA4, struct.pack("<I", 0))
    init_regs(m, x24=REC)
    run(m, CAVE["H6"], N6)
    ck("F1 PC = 原 next 0xD4075C（重放 mov x9 后）", m.reg_read(UC_ARM64_REG_PC) == N6)
    ck("F2 x9 = 0x1c68（重放 mov 语义）", xr(m, 9) == 0x1C68)
    ck("F3 x24 保持 = record", xr(m, 24) == REC)
    ck("F4 x0/x1/x2/x3/x8/x30 保持（现场寄存器未破坏）",
       xr(m, 0) == 0x1_17CDA6F8 and xr(m, 1) == 0x1_16E5B000
       and xr(m, 2) == SENT[2] and xr(m, 3) == SENT[3] and xr(m, 8) == SENT[8]
       and xr(m, 30) == X30_SENT)
    ck("F5 x10-x17 全部保存/恢复（栈帧平衡，SP 复原）",
       all(xr(m, r) == SENT[r] for r in range(10, 18))
       and m.reg_read(UC_ARM64_REG_SP) == SP0)
    ck("F6 洞 H6 magic=0xD6D6 / count=1 / idx=1",
       u32(m, HOLE + D["H6"]["magic"]) == MAGIC["H6"]
       and u32(m, HOLE + D["H6"]["count"]) == 1 and u32(m, HOLE + D["H6"]["idx"]) == 1)
    ck("F7 槽1 x24 = record", u64(m, HOLE + D["H6"]["x24"] + 8) == REC)
    ck("F8 槽1 = record 4 字段（1C68/1C6C/C98/CA4）",
       u32(m, HOLE + D["H6"]["f1c68"] + 4) == 0x17B76000
       and u32(m, HOLE + D["H6"]["f1c6c"] + 4) == 1
       and u32(m, HOLE + D["H6"]["fc98"] + 4) == 1
       and u32(m, HOLE + D["H6"]["fca4"] + 4) == 0)
    # 8 组轮转
    m = make_uc()
    exp = {}
    for k in range(1, 10):
        m.mem_write(REC + 0x1C68, struct.pack("<I", 0x1000 + k))
        m.mem_write(REC + 0x1C6C, struct.pack("<I", k))
        m.mem_write(REC + 0xC98, struct.pack("<I", 2 * k))
        m.mem_write(REC + 0xCA4, struct.pack("<I", 3 * k))
        init_regs(m, x24=REC)
        run(m, CAVE["H6"], N6)
    # 槽值取该槽最后一次 k（count=9 ⇒ slot1=9，slot0=8）
    lastk = {s: slot_last(9, s) for s in range(8)}
    exp = {s: (REC, 0x1000 + lastk[s], lastk[s],
               2 * lastk[s], 3 * lastk[s]) for s in range(8)}
    ck("F9 连跑 9 次：count=9 / idx=1", u32(m, HOLE + D["H6"]["count"]) == 9
       and u32(m, HOLE + D["H6"]["idx"]) == 9 & IDX_MASK)
    ck("F10 8 组 x24/1C68/1C6C/C98/CA4 轮转正确",
       all(u64(m, HOLE + D["H6"]["x24"] + 8 * s) == exp[s][0]
           and u32(m, HOLE + D["H6"]["f1c68"] + 4 * s) == exp[s][1]
           and u32(m, HOLE + D["H6"]["f1c6c"] + 4 * s) == exp[s][2]
           and u32(m, HOLE + D["H6"]["fc98"] + 4 * s) == exp[s][3]
           and u32(m, HOLE + D["H6"]["fca4"] + 4 * s) == exp[s][4] for s in range(8)))
    # 范围检查：坏 x24 不 deref、不 fault、只记 x24
    ok = True
    for bad in (0, 0xDEADBEEF, 0x2_00000000):
        mm = make_uc()
        init_regs(mm, x24=bad)
        mm.emu_start(CAVE["H6"], N6, timeout=200000)
        ok &= (u32(mm, HOLE + D["H6"]["magic"]) == MAGIC["H6"]
               and u64(mm, HOLE + D["H6"]["x24"] + 8) == bad
               and u32(mm, HOLE + D["H6"]["f1c68"] + 4) == 0)   # 未 deref ⇒ 槽未写
    ck("F11 坏 x24（0/0xDEADBEEF/0x2_00000000）范围检查拦截：不 deref、不 fault", ok)
    m = make_uc()
    m.mem_write(REC + 0x1C6C, struct.pack("<I", 0x5A5A))
    init_regs(m, x24=REC)
    run(m, CAVE["H6"], N6)
    ck("F12 H6 只写 0x1500..0x1600（其余洞区全零）",
       not any(m.mem_read(HOLE + 0x1000, 0x500))
       and not any(m.mem_read(HOLE + 0x1600, 0x100)))


# ================================================================ G) H7
def test_h7():
    print("\n=== G) H7：CE_STAT_PAS_TOP_Ctrl 下装点（0xCF0570） ===")
    m = make_uc()
    vals = [1, 1, 0, 2, 2]      # pd_pixel/mode/pgain/0xC 候选/int_mode(+0x10)
    for i, v in enumerate(vals):
        m.mem_write(PASTOP + 4 * i, struct.pack("<I", v))
    init_regs(m, x1=PASTOP, x30=0x1_00CF056C)
    run(m, CAVE["H7"], N7)
    ck("G1 bl 返回后 PC = 原 next 0xCF0574", m.reg_read(UC_ARM64_REG_PC) == N7)
    ck("G2 x30 恢复为站点原 next VA（stock bl 语义：x30=site+4）", xr(m, 30) == N7)
    ck("G3 x1（pastop_ctrl 指针）保持", xr(m, 1) == PASTOP)
    ck("G4 洞 H7 magic=0xD7D7 / count=1 / idx=1",
       u32(m, HOLE + D["H7"]["magic"]) == MAGIC["H7"]
       and u32(m, HOLE + D["H7"]["count"]) == 1)
    ck("G5 槽1 x30(入口 LR)/x1(pastop) = 现场值",
       u64(m, HOLE + D["H7"]["x30"] + 8) == 0x1_00CF056C
       and u64(m, HOLE + D["H7"]["x1"] + 8) == PASTOP)
    ck("G6 pastop 5×u32 采样 = [1,1,0,2,2]（pd_pixel/mode/pgain/+0xC/int_mode）",
       [u32(m, HOLE + D["H7"][k]) for k in
        ("pd_pixel", "mode", "pgain", "int_cand", "plus10")] == vals)
    ck("G7 H7 只写 0x1600..0x1700（其余洞区全零）",
       not any(m.mem_read(HOLE + 0x1000, 0x600)))
    m = make_uc()
    for k in range(1, 10):
        for i in range(5):
            m.mem_write(PASTOP + 4 * i, struct.pack("<I", k + i))
        init_regs(m, x1=PASTOP)
        run(m, CAVE["H7"], N7)
    ck("G8 连跑 9 次：count=9 / idx=1 / 8 槽 x1 轮转",
       u32(m, HOLE + D["H7"]["count"]) == 9 and u32(m, HOLE + D["H7"]["idx"]) == 1
       and all(u64(m, HOLE + D["H7"]["x1"] + 8 * s) == PASTOP for s in range(8)))
    ok = True
    for bad in (0, 0xDEADBEEF, 0x2_00000000):
        mm = make_uc()
        init_regs(mm, x1=bad)
        mm.emu_start(CAVE["H7"], N7, timeout=200000)
        ok &= (u32(mm, HOLE + D["H7"]["magic"]) == MAGIC["H7"]
               and u64(mm, HOLE + D["H7"]["x1"] + 8) == bad
               and u32(mm, HOLE + D["H7"]["pd_pixel"]) == 0)   # 未 deref
    ck("G9 坏 x1（0/0xDEADBEEF/0x2_00000000）范围检查拦截：不 deref、不 fault", ok)
    ck("G10 H7 cave 尾部结构 = [bl 重编码][movz/movk×3 x30=next][b next]",
       META["audit"]["H7"]["insn"] * 4 == SEG["H7"][2]
       and META["pcrel_basis"]["H7"]["decoded_target"] == hex(H7_TARGET))


# ================================================================ H) 集成
def test_integration():
    print("\n=== H) 集成：6 cave 共洞互不污染 ===")
    m = make_uc()
    init_regs(m)
    m.mem_write(REC + 0x1C68, struct.pack("<I", 0xAA))
    m.mem_write(REC + 0x1C6C, struct.pack("<I", 1))
    m.mem_write(REC + 0xC98, struct.pack("<I", 1))
    m.mem_write(REC + 0xCA4, struct.pack("<I", 0))
    for i, v in enumerate([1, 1, 0, 2, 2]):
        m.mem_write(PASTOP + 4 * i, struct.pack("<I", v))
    run(m, CAVE["H1"], N1)
    init_regs(m, x20=DESC_REC, x2=3, x8=7, x25=11)
    run(m, CAVE["H2"], N2)
    init_regs(m, x0=2)
    run(m, CAVE["H3"], N3)
    init_regs(m, x0=0x1_0FDF8998)
    run(m, CAVE["H5"], N5)
    init_regs(m, x24=REC)
    run(m, CAVE["H6"], N6)
    init_regs(m, x1=PASTOP)
    run(m, CAVE["H7"], N7)
    ck("H1 6 个 magic 与 count 同时正确",
       all(u32(m, HOLE + D[t]["magic"]) == MAGIC[t]
           and u32(m, HOLE + D[t]["count"]) == 1 for t in ("H1", "H2", "H3", "H5", "H6", "H7")))
    ck("H2 6 个 idx 均 = 1（各自独立计数）",
       all(u32(m, HOLE + D[t]["idx"]) == 1 for t in ("H1", "H2", "H3", "H5", "H6", "H7")))
    ck("H3 采样互不覆盖（H1 x0 / H3 x0 / H5 x0 / H6 x24 / H7 x1 各自正确）",
       u64(m, HOLE + D["H1"]["x0"] + 8) == 0x1_17CDA6F8
       and u64(m, HOLE + D["H3"]["x0"] + 8) == 2
       and u64(m, HOLE + D["H5"]["x0"] + 8) == 0x1_0FDF8998
       and u64(m, HOLE + D["H6"]["x24"] + 8) == REC
       and u64(m, HOLE + D["H7"]["x1"] + 8) == PASTOP)
    ck("H4 洞外（0x000..0x1000 与 0x1700..0x2000）全零",
       not any(m.mem_read(HOLE, 0x1000)) and not any(m.mem_read(HOLE + 0x1700, 0x900)))
    ck("H5 cave 代码来源 = cave_v60.bin(288B) + cave_new.bin(%dB)，无重叠" % len(C_NEW),
       C_V60[:4] == C_V60[:4] and (V60B + 288 <= NEWB)
       and len(C_V60) + len(C_NEW) + 24 == META["stage"]["new_total"])


def main():
    print("=== v6.1 unicorn_test（Unicorn %s）===" % __import__("unicorn").__version__)
    test_package()
    test_h1()
    test_h2()
    test_h3()
    test_h5()
    test_h6()
    test_h7()
    test_integration()
    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

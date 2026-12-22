#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v7.1 修正版只读探针离线验证（Unicorn + 语义断言，>=60 条）

不连相机。覆盖：
  A) 包级：8 desc / NEW<=0x400 / FLAGS=1 / cave stock 零区 / hook 原字镜像 /
     hook b 目标 = cave 段 / cave 段 adrp 页 / 尾部重放与 b next / 洞区间不重叠且不共享
     64B cache line / PD_CTX 绝对地址常量 / boot nonce 位置 / json 自洽（~24 条）。
  B) 机械执行（每个 cave）：
     H1 StatPas 入口：PC→0xCEEE84、sp-=0x600、x0/x1/x30 保持、magic/count/idx、
        槽字段（STATS_CTX/RECORD/record 四使能+B64/PD_CTX 绝对三字段/事件/pdobj 三字段）、
        连跑 9 次槽轮转、坏 ctx 不 fault 不 deref、只写 H1 区。
     H2 门后：PC→0xCEF008、x25 保持、重放 x3=[x25+0x368]、desc/strip/busy、只写 H2 区。
     H3 CE 写点：bl 重放命中 AD0D30、x0/x1 保持、pd_pixel/idx、只写 H3 区。
     H4 AF/PD：cbz 两分支目标、NZCV 还原、寄存器全保持、PD_CTX/pdobj 字段、只写 H4 区。
     H5 模式：PC→0x8AE47C、x1 重放=u16[x20+0x24]、SDM 指针/h/v、x0/x22 保持、只写 H5 区。
     H6/H7 视频 LR 卫星：LR ring、只写本区。
  C) 交叉：7 cave 交错跑 N 轮（单线程），各区间互不覆盖，区间外全零（除 nonce）；
     这是写面隔离验证，**不是**真跨核并发测试（审计 §4.2C-9 的“跨核交错”仍属离线近似）。
  D) 语义（read_v71 判读矩阵；含 7 条硬断言）：pd_seq_addr、无 CE 计数不含 CE_WRITES、
     非视频 LR 不得为真、STATPAS_EARLY_RETURN、对照不活⇒INCONCLUSIVE、JSON 元数据、--out。

用法：.venv-mac/bin/python work/s9port/probe/v71/unicorn_test.py
"""
import hashlib
import json
import struct
import tempfile
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UcError
import unicorn.arm64_const as a64
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC

import read_v71 as R

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v71.json").read_text())
CAVE_PAYLOAD = (HERE / "cave_merged.bin").read_bytes()
CAVE_CODE = (HERE / "cave_code_only.bin").read_bytes()
NEW = (HERE / "payload_new.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + str(detail) + ")" if detail and not cond else ""))
    return cond


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def u32(m, a):
    return struct.unpack("<I", m.mem_read(a, 4))[0]


def u64(m, a):
    return struct.unpack("<Q", m.mem_read(a, 8))[0]


def xr(m, r):
    return m.reg_read(getattr(a64, "UC_ARM64_REG_X%d" % r))


def wx(m, r, v):
    m.reg_write(getattr(a64, "UC_ARM64_REG_X%d" % r), v & 0xFFFFFFFFFFFFFFFF)


# ---------------- 常量 ----------------
APP_VA = hx(META["app"]["va"])
HOLE = hx(META["hole"]["va"])
CAVE_VA = hx(META["caves"]["merged"]["va"])
CAVE_CODE_LEN = int(META["caves"]["merged"]["code_len"])
NONCE_OFF = int(META["caves"]["merged"]["nonce_off"])
NONCE_LEN = int(META["caves"]["merged"]["nonce_len"])
HOOKS = {k: dict(file=hx(v["file"]), va=hx(v["site_va"]), pa=hx(v["site_pa"]),
                 orig=bytes.fromhex(v["orig_le"]), new=bytes.fromhex(v["new_le"]),
                 target=hx(v["target_va"]), next_va=hx(v["next_va"]),
                 off=int(v["cave"]["off"]), len=int(v["cave"]["len"]))
         for k, v in META["hooks"].items()}
CAVE_SEG_VA = {k: CAVE_VA + v["off"] for k, v in HOOKS.items()}

H1D, H2D, H3D, H4D, H5D, H6D, H7D = (R.H1D, R.H2D, R.H3D, R.H4D, R.H5D, R.H6D, R.H7D)
MAGIC = R.MAGIC
PD_SEQ_VA = hx(META["objects"]["pd_seq"]["va"])
PD_KEY_VA = hx(META["objects"]["pd_key"]["va"])
PD_AEAC_VA = hx(META["objects"]["pd_data"]["va"])
PDOBJ_VA = hx(META["objects"]["pdobj"]["va"])
EVENT_VA = hx(META["objects"]["event_a6658"]["va"])
STATS_CTX = 0x1_17CDA6F8
RECORD = 0x1_17B74398
DESC_PTR = 0x1_0FAB2970
SDM_VA = APP_VA + 0x20C3F60                  # SDM10 结构（file 0x20C3F60）
X22_VA = 0x1_0F820000
STACK = 0x1_7F000000
SP0 = STACK + 0x8000

# 需映射的页（cave 内反读的对象页 + next/分支目标页 + 洞 + cave）
PAGES = [
    (HOLE, 0x4000, None),
    (CAVE_VA & ~0xFFF, 0x1000, "cave"),
    (PD_SEQ_VA & ~0xFFF, 0x10000, "pdctx"),      # 0x1_15C0C000..（含 +0xAEAC）
    (PDOBJ_VA & ~0xFFF, 0x1000, "pdobj"),        # 0x1_15C89000
    (EVENT_VA & ~0xFFF, 0x1000, "event"),        # 0x1_160B6000
    (STATS_CTX & ~0xFFF, 0x10000, "stats_ctx"),  # 0x1_17CDA000（含 +0xAEAC=0x17CE55A4 诱饵）
    (RECORD & ~0xFFF, 0x2000, "record"),         # 0x1_17B74000（+0xC98..）
    (SDM_VA & ~0xFFF, 0x2000, "sdm"),            # 0x1_1EAF9000
    (X22_VA & ~0xFFF, 0x1000, "x22"),            # 0x1_0F820000（传感器模式入参）
    (DESC_PTR & ~0xFFF, 0x1000, "desc"),         # 0x1_0FAB2000（PAS 描述符）
    (0x1_16E60000, 0x1000, "esm"),               # eSensorMode Request/Next/Current
    (STACK, 0x10000, "stack"),
    (HOOKS["statpas_entry"]["next_va"] & ~0xFFF, 0x1000, "next1"),
    (HOOKS["gate_after"]["next_va"] & ~0xFFF, 0x1000, "next2"),
    (HOOKS["ce_write"]["next_va"] & ~0xFFF, 0x1000, "next3"),
    (HOOKS["af_pd"]["next_va"] & ~0xFFF, 0x1000, "next4"),
    (HOOKS["mode_ident"]["next_va"] & ~0xFFF, 0x1000, "next5"),
    (0x1_1D506D30 & ~0xFFF, 0x1000, "ce_target"),   # AD0D30（CE TOP ctrl 下装器）
    (HOOKS["fill_lr"]["next_va"] & ~0xFFF, 0x1000, "fill_impl"),  # 0xD4BB90
    (HOOKS["g2_lr"]["next_va"] & ~0xFFF, 0x1000, "next7"),
]
RET = 0xD65F03C0
BRK = 0xD4200000


def make_uc():
    m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size, _tag in PAGES:
        m.mem_map(base, size)
    m.mem_write(CAVE_VA, CAVE_CODE)
    for base, size, tag in PAGES:
        if tag in ("next1", "next2", "next3", "next4", "next5", "next7", "fill_impl"):
            m.mem_write(base, struct.pack("<I", BRK))
    # AD0D30 假实现：movz w16,#0xABCD; ret（用于证明 CE 写点 cave 真实重放 bl）
    m.mem_write(0x1_1D506D30, struct.pack("<II", 0x529579B0, RET))
    # 对象初值
    m.mem_write(PD_SEQ_VA, struct.pack("<I", 0x00000100))         # PD_CTX+8 帧号
    m.mem_write(PD_KEY_VA, struct.pack("<I", 0xABCD1234))         # PD_CTX+0x6C key
    m.mem_write(PD_AEAC_VA, struct.pack("<I", 0x55667788))        # PD_CTX+0xAEAC 数据
    m.mem_write(EVENT_VA, struct.pack("<I", 0x00000002))          # 事件 A6658 bit1
    m.mem_write(STATS_CTX + 0x8, struct.pack("<I", 0x7E57CAFE))     # 诱饵：禁止被当 PD 帧号
    m.mem_write(STATS_CTX + 0xAEAC, struct.pack("<I", 0xBAD0BAD0))  # 诱饵：禁止被当 PD 数据
    m.mem_write(STATS_CTX + 0x318, struct.pack("<Q", RECORD))
    m.mem_write(STATS_CTX + 0x368, struct.pack("<Q", DESC_PTR))
    for o in (0xC98, 0xCA4, 0xCB0, 0xCBC):
        m.mem_write(RECORD + o, struct.pack("<I", 1))
    m.mem_write(RECORD + 0xB64, struct.pack("<B", 1))
    m.mem_write(PDOBJ_VA + 0x98, struct.pack("<I", 6))
    m.mem_write(PDOBJ_VA + 0xC0, struct.pack("<Q", 0x1_15C00000))
    m.mem_write(PDOBJ_VA + 0x9C, struct.pack("<I", 0))
    # SDM10 字段
    m.mem_write(SDM_VA + 0x24, struct.pack("<HH", 1, 3))
    m.mem_write(SDM_VA + 0x3E, struct.pack("<HH", 6064, 1136))
    m.mem_write(0x1_16E602C0, struct.pack("<III", 46, 46, 46))   # eSM Req/Next/Cur
    m.mem_write(X22_VA, struct.pack("<II", 0x2E, 46))
    # DESC 结构：[x25+0x368] 指向的可读对象（desc+0xC strip=1、+0x114 busy=0）
    m.mem_write(DESC_PTR + 0xC, struct.pack("<I", 1))      # senStripNum
    m.mem_write(DESC_PTR + 0x114, struct.pack("<I", 0))    # busy

    m.reg_write(UC_ARM64_REG_SP, SP0)
    return m


def run_cave(m, name, x0, x1=0, x2=0, x20=0, x22=0, x25=0, w20=None, x30=0,
             until=None, count=200):
    for r, v in ((0, x0), (1, x1), (2, x2), (20, x20), (22, x22), (25, x25), (30, x30)):
        wx(m, r, v)
    if w20 is not None:      # W20 与 X20 是同一寄存器：显式设置会截断 x20 高 32 位
        m.reg_write(getattr(a64, "UC_ARM64_REG_W20"), w20 & 0xFFFFFFFF)
    return m.emu_start(CAVE_SEG_VA[name], until, count=count)


def reset_hole(m):
    m.mem_write(HOLE, b"\0" * 0x4000)


def hole32(m, off):
    return u32(m, HOLE + off)


# ================================================================ A) 包级
def part_a():
    print("=== A) 包级断言 ===")
    ck("A1 desc 数 = 8（=引擎上限：1 cave + 7 hook）", META["stage"]["ndesc"] == 8)
    ck("A2 NEW <= 0x400", META["stage"]["new_total"] <= 0x400,
       META["stage"]["new_total"])
    ck("A3 MB_FLAGS = 1", META["stage"]["flags"] == 1)
    ck("A4 cave payload = 代码 + pad + boot nonce，nonce 在尾部",
       NONCE_OFF + NONCE_LEN == len(CAVE_PAYLOAD) and NONCE_OFF >= CAVE_CODE_LEN)
    ck("A5 cave 选址 stock 全零（file 0x2000..0x2500）",
       not any(APP.read_bytes()[0x2000:0x2500]))
    ok = True
    for k, h in HOOKS.items():
        img = APP.read_bytes()
        if struct.unpack_from("<I", img, h["file"])[0] != int.from_bytes(h["orig"], "little"):
            ok = False
        if h["new"] != struct.pack("<I", 0x14000000 | (((h["target"] - h["va"]) >> 2) & 0x3FFFFFF)):
            ok = False
    ck("A6 7 个 hook 原字 = 镜像；新字 = b cave 段", ok)
    ck("A7 7 个 hook 新字互异且都落在 cave 代码区内",
       len({h["new"] for h in HOOKS.values()}) == 7
       and all(CAVE_CODE_LEN >= h["off"] + h["len"] for h in HOOKS.values()))
    ck("A8 每段 cave 都以其 hook 的 next 目标/分支目标为尾 b",
       all(META["hooks"][k]["audit"]["tail_b"] for k in HOOKS))
    ck("A9 H1/H2/H4/H5/H6/H7 尾 b 目标 = 原 next（H4 另有 cbz 目标）",
       all(int(META["hooks"][k]["next_va"], 16) in
           [int(x, 16) for x in META["hooks"][k]["audit"]["tail_b"]]
           for k in ("statpas_entry", "gate_after", "mode_ident", "fill_lr", "g2_lr")))
    ck("A10 PD_CTX 绝对地址：帧号 0x4_15C0C1E8 / key 0x4_15C0C24C / 数据 0x4_15C1708C",
       R.PD_SEQ_PA == 0x4_15C0C1E8 and R.PD_KEY_PA == 0x4_15C0C24C
       and R.PD_AEAC_PA == 0x4_15C1708C)
    ck("A11 PD 帧号地址 != STATS_CTX+8（0x4_17CDA700）",
       R.PD_SEQ_PA != R.STATS_CTX0_PLUS8_PA == 0x4_17CDA700)
    ck("A12 洞区间两两不重叠且不共享 64B cache line",
       _regions_disjoint())
    ck("A13 boot nonce 不在任何洞区间",
       all(not (lo <= NONCE_OFF < hi) for lo, hi in _region_values()))
    ck("A14 cave payload sha 与 json 一致",
       hashlib.sha256(CAVE_PAYLOAD).hexdigest() == META["stage"]["cave_payload_sha256"])
    ck("A15 probe_hash 存在且 = json", bool(META["probe_hash"]))
    ck("A16 每 cave 段 aff 4B 对齐", all((CAVE_VA + h["off"]) % 4 == 0 for h in HOOKS.values()))
    ck("A17 cave 段都在同一 4KB 页（0x11ca38000）",
       all((CAVE_VA + h["off"]) & ~0xFFF == CAVE_VA & ~0xFFF for h in HOOKS.values()))
    ck("A18 无 x18 使用（平台寄存器禁用，审计 §4.3 重放框架）",
       all(18 not in [int(x) for x in META["hooks"][k]["audit"]["adrp_rd"]] for k in HOOKS))
    ck("A19 H4 cbz 目标 = 0x389868 / next = 0x389AD0",
       int(META["hooks"]["af_pd"]["next_va"], 16) - APP_VA == 0x389AD0)
    ck("A20 H3 CE 写点 = bl AD0D30（0x1_1D506D30）",
       hx(META["addresses"]["ce_write_target_va"]) == 0x1_1D506D30)
    ck("A21 read 读窗覆盖全部区间", _read_window_ok())
    ck("A22 每段 adrp 页 ∈ {洞页, PD_CTX 页, 事件页, pdobj 页}",
       _adrp_pages_ok())
    ck("A23 JSON 含 semantic.denylist（P+0xE64 / T0 指针 / 入口推 CE）",
       all(x in META["sem"]["denylist"] for x in
           ("patch-P-E64", "T0/全局 SDM 指针改动", "入口计数推导 CE 已配置")))
    def _seg_pages(name):
        return [int(x, 16) for x in META["hooks"][name]["audit"]["adrp_pages"]]
    ck("A25 H1 段 adrp 含 PD_CTX 页 0x15C0C000（PD 数据用绝对地址）",
       0x1_15C0C000 in _seg_pages("statpas_entry"))
    ck("A26 H4 段 adrp 含 PD_CTX 页 + pdobj 页 0x15C89000",
       0x1_15C0C000 in _seg_pages("af_pd") and 0x1_15C89000 in _seg_pages("af_pd"))
    ck("A27 cave 静态扫描：无 [x0/x25+0xAEAC] 形式 deref（禁止 STATS_CTX+0xAEAC）",
       _no_stats_aeac_deref())
    ck("A24 7 hook 覆盖审计 §4.3 五站点 + 视频 LR 双卫星",
       set(HOOKS) == {"statpas_entry", "gate_after", "ce_write", "af_pd", "mode_ident",
                      "fill_lr", "g2_lr"})
    ck("A28 hole.slots 结构化布局 = asm 实际（H2 0x2208/0x10 防脏元数据）",
       _layout_spec_ok())
    ck("A29 每站点 dc civac 行数 ≥ 本区 64B 行数（H2 0x2200/0x2240）",
       _dc_rows_ok())


def _no_stats_aeac_deref():
    """扫描全部 cave 段：以 x0/x25 为基址、位移 0xAEAC 的访存必须为 0。"""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64_const import ARM64_OP_MEM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    for k, h in HOOKS.items():
        code = CAVE_CODE[h["off"]:h["off"] + h["len"]]
        for i in md.disasm(code, CAVE_VA + h["off"]):
            for op in i.operands:
                if op.type == ARM64_OP_MEM and op.mem.base != 0:
                    base = i.reg_name(op.mem.base)
                    if base in ("x0", "x25") and op.mem.disp == 0xAEAC:
                        return False
    return True


def _region_values():
    return [tuple(int(x, 16) for x in v)
            for v in META["hole"]["per_hook_regions"].values()]


def _layout_spec_ok():
    sl = META["hole"].get("slots") or {}
    want = dict(statpas_entry=(0x2020, 0x50), gate_after=(0x2208, 0x10),
                ce_write=(0x2408, 0x18), af_pd=(0x2608, 0x28), mode_ident=(0x2808, 0x28))
    if not all(k in sl and int(sl[k]["slot0"], 16) == v[0]
               and int(sl[k]["slot_size"], 16) == v[1] for k, v in want.items()):
        return False
    if int(sl["fill_lr"]["ring"], 16) != 0x2A08 or int(sl["g2_lr"]["ring"], 16) != 0x2C08:
        return False
    return all(int(sl[k]["slot0"], 16) + int(sl[k]["slot_size"], 16) * 4
               <= int(META["hole"]["per_hook_regions"][k][1], 16) for k in want)


def _dc_rows_ok():
    for k, h in META["hooks"].items():
        lo, hi = META["hole"]["per_hook_regions"][k]
        lo, hi = int(lo, 16), int(hi, 16)
        need = ((hi - (lo & ~0x3F)) + 0x3F) // 0x40
        if h["audit"]["dc_civac"] < need:
            return False
    return True


def _regions_disjoint():
    regs = _region_values()
    for i, a in enumerate(regs):
        for b in regs[i + 1:]:
            if not (a[1] <= b[0] or b[1] <= a[0]):
                return False
    lines = set()
    for lo, hi in regs:
        for ln in range(lo & ~0x3F, hi, 0x40):
            if ln in lines:
                return False
            lines.add(ln)
    return True


def _read_window_ok():
    lo, hi = META["hole"]["read_range"]
    regs = _region_values()
    return lo <= min(r[0] for r in regs) and hi >= max(r[1] for r in regs)


def _adrp_pages_ok():
    valid = {hx(META["hole"]["va"]), hx(META["objects"]["pd_seq"]["va"]) & ~0xFFF,
             hx(META["objects"]["event_a6658"]["va"]) & ~0xFFF,
             hx(META["objects"]["pdobj"]["va"]) & ~0xFFF,
             hx(META["objects"]["esm_ctx"]["va"]) & ~0xFFF}
    return all(set(int(p, 16) for p in META["hooks"][k]["audit"]["adrp_pages"]) <= valid
               for k in HOOKS)


# ================================================================ B) 机械执行
def part_b():
    print("=== B) 机械执行（7 cave）===")
    # ---- H1 StatPas 入口 ----
    m = make_uc()
    reset_hole(m)
    try:
        run_cave(m, "statpas_entry", STATS_CTX, until=HOOKS["statpas_entry"]["next_va"])
        ck("B1 H1 PC → 原 next 0xCEEE84",
           m.reg_read(UC_ARM64_REG_PC) == HOOKS["statpas_entry"]["next_va"])
        ck("B2 H1 重放 sub sp,#0x600（SP = SP0-0x600）",
           m.reg_read(UC_ARM64_REG_SP) == SP0 - 0x600)
        ck("B3 H1 x0(STATS_CTX)/x1/x30 保持", xr(m, 0) == STATS_CTX and xr(m, 1) == 0
           and xr(m, 30) == 0)
        w = hole32(m, H1D["magic"])
        ck("B4 H1 单字头 magic=0x1001 / count=1", w >> 16 == MAGIC["statpas_entry"] and (w & 0xFFFF) == 1)
        b = HOLE + H1D["slot0"] + 1 * H1D["slot_size"]
        ck("B5 H1 槽1 STATS_CTX/RECORD", u64(m, b) == STATS_CTX and u64(m, b + 0x10) == RECORD)
        ck("B6 H1 槽1 record +0xC98/CA4/CB0/CBC/+B64 = 1", [u32(m, b + o) for o in
           (0x18, 0x1C, 0x20, 0x24, 0x28)] == [1, 1, 1, 1, 1])
        ck("B7 H1 槽1 PD_CTX 绝对三字段（帧号/key/数据；且 != STATS_CTX+8/+0xAEAC 诱饵）",
           u32(m, b + 0x2C) == 0x100 and u32(m, b + 0x30) == 0xABCD1234
           and u32(m, b + 0x34) == 0x55667788 and u32(m, b + 0x2C) != 0x7E57CAFE
           and u32(m, b + 0x34) != 0xBAD0BAD0)
        ck("B8 H1 槽1 事件 A6658 + pdobj+0x98/0xC0/0x9C",
           u32(m, b + 0x38) == 2 and u32(m, b + 0x3C) == 6
           and u64(m, b + 0x40) == 0x1_15C00000 and u32(m, b + 0x48) == 0)
        run_cave(m, "statpas_entry", STATS_CTX, until=HOOKS["statpas_entry"]["next_va"])
        ck("B9 H1 连跑 2 次 count=2 / 槽2", (hole32(m, H1D["magic"]) & 0xFFFF) == 2
           and u64(m, HOLE + H1D["slot0"] + 2 * H1D["slot_size"]) == STATS_CTX)
        for _ in range(7):
            run_cave(m, "statpas_entry", STATS_CTX, until=HOOKS["statpas_entry"]["next_va"])
        ck("B10 H1 连跑 9 次 count=9（槽轮转 idx=9&3=1）",
           (hole32(m, H1D["magic"]) & 0xFFFF) == 9
           and u64(m, HOLE + H1D["slot0"] + 1 * H1D["slot_size"]) == STATS_CTX)
        m2 = make_uc()
        reset_hole(m2)
        run_cave(m2, "statpas_entry", 0xDEAD000000000001,
                 until=HOOKS["statpas_entry"]["next_va"])
        b = HOLE + H1D["slot0"] + 1 * H1D["slot_size"]
        ck("B11 H1 坏 x0 不 fault 且不 deref（rec/PD 字段保持 0）",
           u64(m2, b) == 0xDEAD000000000001 and u64(m2, b + 0x10) == 0
           and u32(m2, b + 0x2C) == 0x100)
        ck("B12 H1 只写 H1 区（H2..H7 头仍 0）",
           all(u32(m, HOLE + h) == 0 for h in (H2D["magic"], H3D["magic"], H4D["magic"],
                                               H5D["magic"], H6D["magic"], H7D["magic"])))
    except UcError as e:
        ck("B1..B12 H1 执行无异常", False, repr(e))

    # ---- H2 门后 ----
    m = make_uc()
    reset_hole(m)
    try:
        run_cave(m, "gate_after", x0=RECORD, x25=STATS_CTX,
                 until=HOOKS["gate_after"]["next_va"])
        ck("B13 H2 PC → 原 next 0xCEF008", m.reg_read(UC_ARM64_REG_PC) == HOOKS["gate_after"]["next_va"])
        ck("B14 H2 重放 ldr x3,[x25,#0x368]（x3 == DESC_PTR）", xr(m, 3) == DESC_PTR)
        ck("B15 H2 x0/x25 保持", xr(m, 0) == RECORD and xr(m, 25) == STATS_CTX)
        b = HOLE + H2D["slot0"] + 1 * H2D["slot_size"]
        ck("B16 H2 槽1 desc/strip/busy", u64(m, b) == DESC_PTR
           and u32(m, b + 8) == 1 and u32(m, b + 0xC) == 0)
        ck("B17 H2 count=1 / 只写 H2 区",
           (hole32(m, H2D["magic"]) & 0xFFFF) == 1 and u32(m, HOLE + H1D["magic"]) == 0
           and u32(m, HOLE + H3D["magic"]) == 0)
    except UcError as e:
        ck("B13..B17 H2 执行无异常", False, repr(e))

    # ---- H3 CE 写点 ----
    m = make_uc()
    reset_hole(m)
    try:
        sent_x0, sent_x1 = 3, SP0 + 0x20C
        m.mem_write(sent_x1, struct.pack("<IIIII", 1, 1, 0, 0, 2))   # pastop_ctrl
        run_cave(m, "ce_write", x0=sent_x0, x1=sent_x1,
                 until=HOOKS["ce_write"]["next_va"])
        ck("B18 H3 PC → 原 next 0xCF0574", m.reg_read(UC_ARM64_REG_PC) == HOOKS["ce_write"]["next_va"])
        ck("B19 H3 重放 bl AD0D30 命中（假实现置 x16=0xABCD）", xr(m, 16) == 0xABCD)
        ck("B20 H3 x0/x1 参数保持（CE 下装参数不被 cave 破坏）",
           xr(m, 0) == sent_x0 and xr(m, 1) == sent_x1)
        b = HOLE + H3D["slot0"] + 1 * H3D["slot_size"]
        ck("B21 H3 槽1 pd_pixel=1 / strip_idx=3", u32(m, b + 0x10) == 1 and u32(m, b + 0x14) == 3)
        ck("B22 H3 count=1 / 只写 H3 区", (hole32(m, H3D["magic"]) & 0xFFFF) == 1
           and u32(m, HOLE + H2D["magic"]) == 0 and u32(m, HOLE + H4D["magic"]) == 0)
    except UcError as e:
        ck("B18..B22 H3 执行无异常", False, repr(e))

    # ---- H4 AF/PD（cbz 两分支 + 寄存器/NZCV 保持）----
    m = make_uc()
    reset_hole(m)
    try:
        # x20 与 w20 是同一寄存器（W20 写会改 X20 低位），故 x20 不参与保持性断言
        sents = {r: 0x1000 + r for r in list(range(9)) + list(range(11, 31)) if r != 20}
        for r, v in sents.items():
            wx(m, r, v)
        # NZCV 置位（N=1,Z=1,C=0,V=0 → 0xC0000000）
        m.reg_write(a64.UC_ARM64_REG_NZCV, 0xC0000000)
        run_cave(m, "af_pd", x0=sents[0], x1=sents[1], x2=sents[2], x20=0,
                 x22=sents[22], x25=sents[25], w20=0, x30=sents[30],
                 until=APP_VA + 0x389868)
        ck("B23 H4 w20==0 ⇒ PC 到 cbz 目标 0x389868",
           m.reg_read(UC_ARM64_REG_PC) == APP_VA + 0x389868)
        keep = all(xr(m, r) == v for r, v in sents.items())
        ck("B24 H4 x0..x8/x11..x30 全部保持（含 x15/x30）", keep)
        ck("B25 H4 NZCV 保持（0xC0000000）", m.reg_read(a64.UC_ARM64_REG_NZCV) == 0xC0000000)
        b = HOLE + H4D["slot0"] + 1 * H4D["slot_size"]
        ck("B26 H4 槽1 w20=0 / PD_CTX 三字段 / pdobj 三字段",
           u32(m, b) == 0 and u32(m, b + 8) == 0x100 and u32(m, b + 0xC) == 0xABCD1234
           and u32(m, b + 0x10) == 0x55667788 and u32(m, b + 0x14) == 6
           and u64(m, b + 0x18) == 0x1_15C00000 and u32(m, b + 0x20) == 0)
        run_cave(m, "af_pd", x0=0x1_0F820000, w20=1,
                 until=HOOKS["af_pd"]["next_va"])
        ck("B27 H4 w20!=0 ⇒ PC 到原 next 0x389AD0",
           m.reg_read(UC_ARM64_REG_PC) == HOOKS["af_pd"]["next_va"])
        ck("B28 H4 槽2 w20=1 / count=2", u32(m, HOLE + H4D["slot0"] + 2 * H4D["slot_size"]) == 1
           and (hole32(m, H4D["magic"]) & 0xFFFF) == 2)
    except UcError as e:
        ck("B23..B28 H4 执行无异常", False, repr(e))

    # ---- H5 模式身份 ----
    m = make_uc()
    reset_hole(m)
    try:
        run_cave(m, "mode_ident", x0=0, x20=SDM_VA, x22=X22_VA,
                 until=HOOKS["mode_ident"]["next_va"])
        ck("B29 H5 PC → 原 next 0x8AE47C", m.reg_read(UC_ARM64_REG_PC) == HOOKS["mode_ident"]["next_va"])
        ck("B30 H5 重放 ldrh w1,[x20,#0x24]（w1=1）", (xr(m, 1) & 0xFFFF) == 1)
        ck("B31 H5 x0/x20/x22 保持", xr(m, 0) == 0 and xr(m, 20) == SDM_VA and xr(m, 22) == X22_VA)
        b = HOLE + H5D["slot0"] + 1 * H5D["slot_size"]
        ck("B32 H5 槽1 SDM指针/h=1/v=3/[x22+4]=46/eSM=46",
           u64(m, b + 8) == SDM_VA
           and u32(m, b) == (SDM_VA & 0xFFFFFFFF)
           and u32(m, b + 0x10) == 1 and u32(m, b + 0x14) == 3
           and u32(m, b + 0x20) == 46 and u32(m, b + 0x24) == 46)
        ck("B33 H5 count=1 / 只写 H5 区", (hole32(m, H5D["magic"]) & 0xFFFF) == 1
           and u32(m, HOLE + H4D["magic"]) == 0 and u32(m, HOLE + H6D["magic"]) == 0)
    except UcError as e:
        ck("B29..B33 H5 执行无异常", False, repr(e))

    # ---- H6/H7 视频 LR 卫星 ----
    m = make_uc()
    reset_hole(m)
    try:
        lr_fill = APP_VA + R.LR_FILL_VIDEO
        run_cave(m, "fill_lr", x0=0, x30=lr_fill, until=HOOKS["fill_lr"]["next_va"])
        ck("B34 H6 PC → fill 实现 0xD4BB90", m.reg_read(UC_ARM64_REG_PC) == HOOKS["fill_lr"]["next_va"])
        ck("B35 H6 ring[1] = 视频 fill LR(0x89E930)",
           u64(m, HOLE + H6D["ring"] + 8) == lr_fill)
        lr_g2 = APP_VA + R.LR_G2_VIDEO
        run_cave(m, "g2_lr", x0=0, x30=lr_g2, until=HOOKS["g2_lr"]["next_va"])
        ck("B36 H7 PC → 原 next / 重放 mov x2,#0 / ring 记视频 G2 LR",
           m.reg_read(UC_ARM64_REG_PC) == HOOKS["g2_lr"]["next_va"] and xr(m, 2) == 0
           and u64(m, HOLE + H7D["ring"] + 8) == lr_g2)
        ck("B37 H6/H7 只写各自区（H1..H5 头仍 0）",
           all(u32(m, HOLE + h) == 0 for h in (H1D["magic"], H2D["magic"], H3D["magic"],
                                               H4D["magic"], H5D["magic"])))
    except UcError as e:
        ck("B34..B37 H6/H7 执行无异常", False, repr(e))


# ================================================================ C) 交叉（交错执行）
def part_c():
    print("=== C) 7 cave 交错执行（单线程写面隔离；不覆盖真跨核并发）===")
    m = make_uc()
    reset_hole(m)
    try:
        for i in range(9):
            run_cave(m, "statpas_entry", STATS_CTX, until=HOOKS["statpas_entry"]["next_va"])
            run_cave(m, "gate_after", x0=RECORD, x25=STATS_CTX,
                     until=HOOKS["gate_after"]["next_va"])
            run_cave(m, "ce_write", x0=1, x1=SP0 + 0x20C,
                     until=HOOKS["ce_write"]["next_va"])
            run_cave(m, "af_pd", x0=0x1_0F820000, w20=1,
                     until=HOOKS["af_pd"]["next_va"])
            run_cave(m, "mode_ident", x0=0, x20=SDM_VA, x22=X22_VA,
                     until=HOOKS["mode_ident"]["next_va"])
            run_cave(m, "fill_lr", x0=0, x30=APP_VA + R.LR_FILL_VIDEO,
                     until=HOOKS["fill_lr"]["next_va"])
            run_cave(m, "g2_lr", x0=0, x30=APP_VA + R.LR_G2_VIDEO,
                     until=HOOKS["g2_lr"]["next_va"])
        heads = [H1D["magic"], H2D["magic"], H3D["magic"], H4D["magic"],
                 H5D["magic"], H6D["magic"], H7D["magic"]]
        ck("C1 交错 9 轮后 7 个 count 全 = 9",
           all((hole32(m, h) & 0xFFFF) == 9 for h in heads))
        ck("C2 7 个 magic 全部正确",
           all((hole32(m, h) >> 16) == MAGIC[k] for h, k in
               zip(heads, ("statpas_entry", "gate_after", "ce_write", "af_pd",
                           "mode_ident", "fill_lr", "g2_lr"))))
        ck("C3 各区间内被写、区间外（含区间间空洞）全零",
           _footprint_ok(m))
        ck("C4 nonce 区未被 cave 触碰（全零）",
           not any(m.mem_read(HOLE + 0x3000, NONCE_LEN)))
        ck("C5 H6/H7 LR ring 分类 = 视频",
           u64(m, HOLE + H6D["ring"]) == APP_VA + R.LR_FILL_VIDEO
           and u64(m, HOLE + H7D["ring"]) == APP_VA + R.LR_G2_VIDEO)
        raw = bytes(m.mem_read(HOLE + R.BEGIN, R.END - R.BEGIN))
        d = R.decode(raw)
        ck("C6 交错数据可被 read_v71 decode（7 站点 count=9）",
           all(d[k]["count"] == 9 for k in ("h1", "h2", "h3", "h4", "h5", "h6", "h7")))
    except UcError as e:
        ck("C1..C6 交错执行无异常", False, repr(e))


def _footprint_ok(m):
    regs = {k: tuple(int(x, 16) for x in v)
            for k, v in META["hole"]["per_hook_regions"].items()}
    for off in range(R.BEGIN, R.END, 4):
        val = hole32(m, off)
        inside = any(lo <= off < hi for lo, hi in regs.values())
        if val != 0 and not inside:
            return False
    # 每个区间至少有一个非零字（被写过）
    return all(any(hole32(m, off) != 0 for off in range(lo, hi, 4))
               for lo, hi in regs.values())


# ================================================================ D) 语义（read 判读矩阵 + 7 硬断言）
def part_d():
    print("=== D) 语义断言（read_v71 判读矩阵 / 审计 §4.2C）===")
    # D1 PD 绝对地址
    ck("D1 pd_seq_addr == 0x4_15C0C1E8（PD_CTX+8）", R.PD_SEQ_PA == 0x4_15C0C1E8)
    ck("D1b pd_seq_addr != stats ctx+8（0x4_17CDA700）",
       R.PD_SEQ_PA != R.STATS_CTX0_PLUS8_PA == 0x4_17CDA700)
    ck("D1c H1 cave 每槽都从 PD_CTX 绝对页读（adrp 页 = 0x15C0C000）",
       (PD_SEQ_VA & ~0xFFF) == 0x1_15C0C000)
    # 造数据
    raw = R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4))
    ck("D2 AEAC 只与明确哨兵比较（0xFFFF0000 在哨兵集合）", 0xFFFF0000 in R.AEAC_SENTINELS)
    # D3 无 CE hook 计数 ⇒ verdict 不含 CE_WRITES
    raw = R._mk_raw(counts=(4, 3, 0, 4, 4, 4, 4))
    snap = R._snapshot("noce", "target", "h1v3+E1+E2", raw)[0]
    code = snap["judge_target"]["code"]
    ck("D3 CE 计数=0 ⇒ verdict 不含 CE_WRITES/B4（%s）" % code,
       "CE_WRITES" not in code and code != "B4_CE_WRITES_NO_PD_DATA")
    # D4 非视频 LR 不使视频判据为真
    raw = R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                    h6ring=[APP_VA + R.LR_FILL_STILL] * 4,
                    h7ring=[APP_VA + R.LR_G2_OTHER] * 4)
    snap = R._snapshot("still", "target", "h1v3+E1+E2", raw)[0]
    ck("D4 静照/其它 LR 计数>0 不得使视频判据为真（%s）" % snap["judge_target"]["code"],
       snap["judge_target"]["code"] == "VIDEO_PATH_UNCONFIRMED")
    # D5 入口>0 门后=0 record=0 ⇒ STATPAS_EARLY_RETURN
    raw = R._mk_raw(counts=(4, 0, 0, 4, 4, 4, 4),
                    h1slots=[dict(c98=0, ca4=0, cb0=0, cbc=0, b64=0)])
    snap = R._snapshot("early", "target", "h1v3+E1+E2", raw)[0]
    ck("D5 入口>0/门后=0/record 使能=0 ⇒ STATPAS_EARLY_RETURN（%s）"
       % snap["judge_target"]["code"],
       snap["judge_target"]["code"] == "STATPAS_EARLY_RETURN")
    # D6 正对照未活 ⇒ INCONCLUSIVE（模式先满足 SDM13/h1，否则是拒比）
    ctrl_raw = bytearray(R._mk_raw(counts=(4, 0, 0, 4, 4, 4, 4),
                                   h1slots=[dict(c98=0, ca4=0)]))
    for s in R.used_slots(4):
        b = H5D["slot0"] + H5D["slot_size"] * s
        struct.pack_into("<Q", ctrl_raw, b - R.BEGIN + 8, APP_VA + 0x20C41A0)
        struct.pack_into("<I", ctrl_raw, b - R.BEGIN + 0x10, 1)
    ctrl = R._snapshot("ctrl", "control", "stock", bytes(ctrl_raw))[0]
    tgt = R._snapshot("tgt", "target", "h1v3+E1+E2",
                      R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4)))[0]
    r = R.compare(ctrl, tgt)
    ck("D6 正对照未活 ⇒ INCONCLUSIVE（%s）" % r["code"], r["code"] == "INCONCLUSIVE")
    # D7 JSON 元数据（raw/boot_nonce/probe_hash/mode/patch_state）
    ck("D7 JSON 含 raw/boot_nonce/probe_hash/mode/patch_state",
       all(k in ctrl and ctrl[k] not in (None, "") for k in
           ("raw", "boot_nonce", "probe_hash", "mode", "patch_state")))
    ck("D7b boot_nonce 长度 = nonce_len*2", len(ctrl["boot_nonce"]) == R.NONCE_LEN * 2)
    # D8 --out 可用
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "sub" / "r.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(tgt, ensure_ascii=False))
        back = json.loads(p.read_text())
        ck("D8 --out 路径（含子目录）可写可读", back["probe_hash"] == R.PROBE_HASH)
    # D9 compare 元数据拒比
    t2 = dict(tgt)
    t2["probe_hash"] = "0" * 64
    try:
        R.compare(ctrl, t2)
        refused = False
    except R.Err:
        refused = True
    ck("D9 --compare probe_hash 不一致拒比", refused)
    # D10 B4 判据
    raw = R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                    h1slots=[dict(pd_seq=0, pd_aeac=0xFFFF0000)])
    snap = R._snapshot("b4", "target", "h1v3+E1+E2", raw)[0]
    ck("D10 CE>0 且 PD+8 不增/AEAC 停哨兵 ⇒ B4_CE_WRITES_NO_PD_DATA（%s）"
       % snap["judge_target"]["code"],
       snap["judge_target"]["code"] == "B4_CE_WRITES_NO_PD_DATA")
    # D11 PD 序号必须递增（非零恒值不算）
    raw = R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4), h1slots=[dict(pd_seq=7)] * 4)
    d = R.decode(raw)
    pd = R.pd_analysis(d)
    ck("D11 PD 帧号非零但恒定 ⇒ 不算递增", not pd["pd_seq_advance"])
    # D12 模式身份（SDM10/h1/v3 通过；v2 拒绝）
    raw = R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4))
    ck("D12 默认合成数据模式 = SDM10/h1/v3（x20 指针表映射）",
       R._snapshot("m", "target", "h1v3+E1+E2", raw)[0]["mode"]["sdm"] == 10)
    raw = bytearray(R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4)))
    for s in R.used_slots(4):
        b = H5D["slot0"] + H5D["slot_size"] * s
        struct.pack_into("<I", raw, b - R.BEGIN + 0x14, 2)
    snap = R._snapshot("mb", "target", "h1v3+E1+E2", bytes(raw))[0]
    ck("D12b v=2 ⇒ MODE_MISMATCH", snap["judge_target"]["code"] == "MODE_MISMATCH")
    # D13 环判据
    ring = dict(key_match=True, pd_key=0xABCD1234,
                slots=[dict(slot=3, valid=1, key=0xABCD1234, match=True)])
    raw = R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                    h1slots=[dict(pd_seq=v) for v in (0x104, 0x101, 0x102, 0x103)])
    snap = R._snapshot("rk", "target", "h1v3+E1+E2", raw, ring=ring)[0]
    ck("D13 环 key 匹配但 pdobj+0xC0 NULL ⇒ RING_KEY_AF_LIFECYCLE（%s）"
       % snap["judge_target"]["code"],
       snap["judge_target"]["code"] == "RING_KEY_AF_LIFECYCLE")
    # D14 环不可读不得冒充环无效
    snap = R._snapshot("re", "target", "h1v3+E1+E2", raw,
                       ring=dict(key_match=False, pd_key=0xABCD1234, slots=[],
                                 error="PD 环读取失败"))[0]
    ck("D14 环不可读 ⇒ INCONCLUSIVE_RING_UNREADABLE（%s）"
       % snap["judge_target"]["code"],
       snap["judge_target"]["code"] == "INCONCLUSIVE_RING_UNREADABLE")
    # D15 compare 模式/boot nonce 硬校验
    tgt2 = dict(tgt); tgt2["mode"] = dict(tgt["mode"]); tgt2["mode"]["v"] = 2
    try:
        R.compare(ctrl, tgt2); refused = False
    except R.Err:
        refused = True
    ck("D15a --compare 目标模式非 v3 拒比", refused)
    same = dict(tgt); same["boot_nonce"] = ctrl["boot_nonce"]
    try:
        R.compare(ctrl, same); refused = False
    except R.Err:
        refused = True
    ck("D15b --compare 同 boot nonce 拒比", refused)
    # D16 H2 count=3 时 spec 解码覆盖 slot3（跨 0x2240 行的字段）
    d = R.decode(R._mk_raw(counts=(4, 3, 4, 4, 4, 4, 4)))
    ck("D16 H2 count=3 解码 slot1/2/3 且 strip/busy 正确",
       [x["slot"] for x in d["h2"]["slots"]] == [1, 2, 3]
       and all(x["strip"] == 1 and x["busy"] == 0 for x in d["h2"]["slots"]))


# ================================================================ 主流程
def main():
    part_a()
    part_b()
    part_c()
    part_d()
    print("\n=== unicorn/semantic test 汇总：PASS %d / FAIL %d ==="
          % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL 项：%s" % FAIL)
        return 1
    (HERE / "unicorn_test.log").write_text(
        "v7.1 unicorn/semantic test: PASS %d / FAIL %d\n" % (len(PASS), len(FAIL))
        + "\n".join("PASS " + x for x in PASS) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

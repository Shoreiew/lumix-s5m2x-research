#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unicorn_test.py -- v6.6「drive 描述符指针现场采样」离线行为验收（Unicorn，不连相机）

覆盖（>=18 断言）：
  A) 包级：2 desc / NEW=312B<=0x400 / FLAGS=1 / 窗0/窗1 / desc 顺序+src_off / PA=VA+0x3_00000000 /
     cave 落 stock 零区 file 0x2080..0x2200 / 站点原字镜像断言 / hook 新 b 目标=cave /
     cave 尾部 b 0x983630。
  B) 静态审计：无 adrp、早 flush（dc+dsb）在首个 ldrb 之前、NZCV 保存恢复、栈帧成对、
     x30 无写入、重放尾调用。
  C) 行为（主路径）：PC 停在 0x983630 / x0/x1/x30/SP/NZCV/x9-x14 保持 / 洞 magic/count/idx /
     x0/x1/LR ring / geom / class。
  D) SDM10 指针 + h1v3 字段 ⇒ geom lo/hi、class=1。
  E) 其它 SDM 槽（id7/slot7 VA 0x1_1EAF9A20）⇒ class=2。
  F) 非 SDM 指针（0x1_16001000）⇒ class=0、geom=0、不 fault。
  G) 非法指针（x0=0 高 4bit≠0x11）⇒ 不 deref、不 fault、仍计数。
  H) 返回路径：0x983630 内 ret → 回 x30=0x1_1D2D1748（G2 链返回地址）。
  I) ring 绕环：9 次 ⇒ count=9 / idx=1 / slot0=第 8 次 / slot1=第 9 次。
  J) 洞写面：只写 0x1E80..0x1FB0；洞其余全零。

用法：.venv-mac/bin/python work/s9port/probe/v66/unicorn_test.py
"""
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import (UC_ARM64_REG_SP, UC_ARM64_REG_PC, UC_ARM64_REG_NZCV,
                                 UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X30)
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
META = json.loads((HERE / "build_v66.json").read_text())
CAVE = (HERE / "cave_v66.bin").read_bytes()
APP = ROOT / "work" / "compress_pr_app.bin"

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    detail = "" if detail == "" else str(detail)
    (PASS if cond else FAIL).append(name)
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("  (" + detail + ")" if detail else ""))
    return cond


def hx(v):
    return int(v, 16) if isinstance(v, str) else int(v)


APP_VA = hx(META["app"]["va"])
APP_PA = hx(META["app"]["pa"])
CAVE_VA = hx(META["cave"]["va"])
CAVE_PA = hx(META["cave"]["pa"])
HOLE_VA = hx(META["hole"]["va"])
HOLE_PA = hx(META["hole"]["pa"])
H0 = hx(META["hole"]["off"])            # 0x1E80
SITE = META["site"]
SITE_VA = hx(SITE["va"])
SITE_STOCK = hx(SITE["stock_word"])
NEW_WORD = hx(SITE["new_word"])
COPY_VA = hx(SITE["copy"]["va"])
G2_LR = hx(SITE["g2_chain_caller"]["ret_va"])
MAGIC = hx(META["hole"]["magic"])
SDM10_VA = hx(META["sdm"]["sdm10"]["va"])
SDM10_FILE = hx(META["sdm"]["sdm10"]["file"])
ID7_VA = 0x1_1EAF9A20
NONSDM_VA = 0x1_16001000
L = dict(magic=0x000, count=0x004, idx=0x008,
         x0_ring=0x010, x1_ring=0x050, lr_ring=0x090, geom_ring=0x0D0, class_ring=0x110)
HOLE_LEN = 0x130

DESC_PAGE = SDM10_VA & ~0xFFF
COPY_PAGE = COPY_VA & ~0xFFF
CALLER_PAGE = G2_LR & ~0xFFF
STACK = 0x1_7F000000
SP0 = STACK + 0x8000
NONSDM_PAGE = NONSDM_VA & ~0xFFF
RET = struct.pack("<I", 0xD65F03C0)
NOP = struct.pack("<I", 0xD503201F)
SENT = dict(X9=0x9000, X10=0x9010, X11=0x9020, X12=0x9030, X13=0x9040, X14=0x9050)
ENTRY_NZCV = 0xF0000000

md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)


def new_uc():
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in [(HOLE_VA, 0x2000), (CAVE_VA & ~0xFFF, 0x1000), (DESC_PAGE, 0x2000),
                       (COPY_PAGE, 0x1000), (CALLER_PAGE, 0x1000), (STACK, 0x10000),
                       (NONSDM_PAGE, 0x1000)]:
        uc.mem_map(base, size)
    uc.mem_write(CAVE_VA, CAVE)
    uc.mem_write(COPY_VA, RET)
    uc.mem_write(CALLER_PAGE, NOP * (0x1000 // 4))   # until 目标页填 nop
    return uc


def write_desc(uc, va, data=b"", size=192, base=None):
    if base is not None:
        uc.mem_write(base, data)
        return
    uc.mem_write(va, data + bytes(size - len(data)))


def run(src_va, x0, x1=0x1_16001200, x30=G2_LR, until=None, desc_va=None, desc=None,
        nzcv=ENTRY_NZCV, extra=None):
    """跑一次 cave：从 src_va 到 until（默认 COPY_VA）或直到 ret 回 caller。"""
    uc = new_uc()
    if desc is not None and desc_va is not None:
        write_desc(uc, desc_va, desc)
    if extra is not None:
        extra(uc)
    uc.reg_write(UC_ARM64_REG_SP, SP0)
    uc.reg_write(UC_ARM64_REG_NZCV, nzcv)
    for r, v in SENT.items():
        uc.reg_write(getattr(__import__("unicorn.arm64_const", fromlist=[r]),
                             "UC_ARM64_REG_" + r), v)  # x9..x14 哨兵
    uc.reg_write(UC_ARM64_REG_X0, x0)
    uc.reg_write(UC_ARM64_REG_X1, x1)
    uc.reg_write(UC_ARM64_REG_X30, x30)
    uc.emu_start(src_va, until if until is not None else COPY_VA)
    return uc


def hole(uc):
    return uc.mem_read(HOLE_VA + H0, HOLE_LEN)


def dec(h):
    d = dict(magic=struct.unpack_from("<I", h, L["magic"])[0],
             count=struct.unpack_from("<I", h, L["count"])[0],
             idx=struct.unpack_from("<I", h, L["idx"])[0],
             x0=[struct.unpack_from("<Q", h, L["x0_ring"] + 8 * i)[0] for i in range(8)],
             x1=[struct.unpack_from("<Q", h, L["x1_ring"] + 8 * i)[0] for i in range(8)],
             lr=[struct.unpack_from("<Q", h, L["lr_ring"] + 8 * i)[0] for i in range(8)],
             geom=[struct.unpack_from("<II", h, L["geom_ring"] + 8 * i) for i in range(8)],
             cls=[struct.unpack_from("<I", h, L["class_ring"] + 4 * i)[0] for i in range(8)])
    return d


def reg(uc, name):
    """name 取 X0..X30 / SP / NZCV / PC（unicorn.arm64_const 常量名规律）。"""
    from unicorn.arm64_const import (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                     UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5,
                                     UC_ARM64_REG_X6, UC_ARM64_REG_X7, UC_ARM64_REG_X8,
                                     UC_ARM64_REG_X9, UC_ARM64_REG_X10, UC_ARM64_REG_X11,
                                     UC_ARM64_REG_X12, UC_ARM64_REG_X13, UC_ARM64_REG_X14,
                                     UC_ARM64_REG_X30)
    m = {"X0": UC_ARM64_REG_X0, "X1": UC_ARM64_REG_X1, "X2": UC_ARM64_REG_X2,
         "X3": UC_ARM64_REG_X3, "X4": UC_ARM64_REG_X4, "X5": UC_ARM64_REG_X5,
         "X6": UC_ARM64_REG_X6, "X7": UC_ARM64_REG_X7, "X8": UC_ARM64_REG_X8,
         "X9": UC_ARM64_REG_X9, "X10": UC_ARM64_REG_X10, "X11": UC_ARM64_REG_X11,
         "X12": UC_ARM64_REG_X12, "X13": UC_ARM64_REG_X13, "X14": UC_ARM64_REG_X14,
         "X30": UC_ARM64_REG_X30, "SP": UC_ARM64_REG_SP, "NZCV": UC_ARM64_REG_NZCV,
         "PC": UC_ARM64_REG_PC}
    return uc.reg_read(m[name.upper()])


def main():
    img = APP.read_bytes()
    # ================= A) 包级 =================
    print("=== A) 包级 ===")
    ck("desc 数 = 2（1 cave + 1 hook）", len(META["stage"]["descs"]) == 2)
    ck("NEW = %dB ≤ 0x400" % META["stage"]["new_total"], META["stage"]["new_total"] <= 0x400)
    ck("NEW = cave + 4B hook", META["stage"]["new_total"] == len(CAVE) + 4)
    ck("FLAGS=1", META["stage"]["flags"] == 1)
    ck("窗0=0x4_10000000..0x4_30000000 / 窗1(洞)=0x4_1A000000..0x4_1A002000",
       [hx(x) for x in META["stage"]["win0"]] == [0x4_10000000, 0x4_30000000]
       and [hx(x) for x in META["stage"]["win1"]] == [0x4_1A000000, 0x4_1A002000])
    ck("所有 desc PA = VA + 0x3_00000000 且在窗0",
       all(hx(d["pa"]) == hx(d["va"]) + 0x3_00000000
           and 0x4_10000000 <= hx(d["pa"]) < 0x4_30000000 for d in META["stage"]["descs"]))
    ck("desc src_off 连续 [0, len(cave)]",
       [d["src_off"] for d in META["stage"]["descs"]] == [0, len(CAVE)]
       and sum(d["len"] for d in META["stage"]["descs"]) == META["stage"]["new_total"])
    ck("cave file 0x2080..%#x stock 全零（镜像）" % (SITE["new_le"] and 0x2080 + len(CAVE)),
       not any(img[0x2080:0x2080 + len(CAVE)]))
    ck("站点原字 file 0x9782C0 == 0x%08X（镜像）" % SITE_STOCK,
       struct.unpack_from("<I", img, 0x9782C0)[0] == SITE_STOCK)
    ck("hook live 允许集合含 stock 原字与本包 b",
       SITE["stock_le"] in SITE["live_ok"] and SITE["new_le"] in SITE["live_ok"])
    ck("hook 新 b 解码目标 = cave VA（%#x）" % CAVE_VA,
       (NEW_WORD & 0xFC000000) == 0x14000000 and dec_b_site() == CAVE_VA)

    # ================= B) 静态审计 =================
    print("=== B) 静态审计（反汇编）===")
    insns = list(md.disasm(CAVE, CAVE_VA))
    texts = ["%s %s" % (i.mnemonic, i.op_str) for i in insns]
    ck("cave 反汇编 %d 条完整" % len(insns), len(insns) == len(CAVE) // 4)
    ck("无 adrp/adr", not any(t.startswith("adrp") or t.startswith("adr ") for t in texts))
    ck("dc civac ×6 + dsb ×2",
       sum(t.startswith("dc civac") for t in texts) == 6
       and sum(t.startswith("dsb") for t in texts) == 2)
    ldrb_idx = next(i for i, t in enumerate(texts) if t.startswith("ldrb"))
    flush_before = any(t.startswith("dsb") for t in texts[:ldrb_idx]) and \
        any(t.startswith("dc civac") for t in texts[:ldrb_idx])
    ck("早 flush（dc+dsb）在首个 ldrb deref 之前", flush_before, "ldrb_idx=%d" % ldrb_idx)
    ck("NZCV 保存/恢复成对",
       any(t.startswith("mrs") and "nzcv" in t for t in texts)
       and any(t.startswith("msr") and "nzcv" in t for t in texts))
    ck("栈帧 stp×3 / ldp×3 成对",
       sum(t.startswith("stp") and "[sp" in t for t in texts) == 3
       and sum(t.startswith("ldp") and "[sp" in t for t in texts) == 3)
    ck("范围检查 lsr x0,#28 + cmp #0x11 + b.ne",
       sum(t.startswith("lsr") and "#0x1c" in t for t in texts) == 1
       and sum(t.startswith("cmp") and "#0x11" in t for t in texts) == 1
       and sum(t.startswith("b.ne") for t in texts) == 1)
    ck("无 x30 写入（mov/movk/movz x30 0 处；只有 str x30 进洞）",
       not any(t.split()[0] in ("mov", "movk", "movz") and t.split()[1] == "x30" for t in texts))
    last = texts[-1]
    ck("尾条 = b 0x983630（dec 目标 = %#x）" % COPY_VA,
       last.startswith("b") and dec_b(CAVE_VA + len(CAVE) - 4,
                                      struct.unpack_from("<I", CAVE, len(CAVE) - 4)[0]) == COPY_VA)

    # ================= C) 主路径（SDM10 + stock 全 0） =================
    print("=== C) 主路径（x0=SDM10 stock）===")
    uc = run(CAVE_VA, SDM10_VA, desc_va=SDM10_VA)
    ck("PC 停在 0x983630（%#x）" % COPY_VA, reg(uc, "PC") == COPY_VA)
    ck("x0/x1 原样（交给 0x983630 的入参不变）",
       reg(uc, "X0") == SDM10_VA and reg(uc, "X1") == 0x1_16001200)
    ck("x30 仍 = G2 链返回地址 0x89B748", reg(uc, "X30") == G2_LR, hex(reg(uc, "X30")))
    ck("SP 恢复", reg(uc, "SP") == SP0)
    ck("NZCV 恢复（入口 0xF0000000）", reg(uc, "NZCV") == ENTRY_NZCV, hex(reg(uc, "NZCV")))
    ck("x9-x14 恢复",
       all(reg(uc, k) == v for k, v in SENT.items()))
    h = hole(uc)
    d = dec(h)
    ck("magic=0xDFDF / count=1 / idx=1", d["magic"] == MAGIC and d["count"] == 1 and d["idx"] == 1)
    ck("x0 ring[1] = SDM10", d["x0"][1] == SDM10_VA, hex(d["x0"][1]))
    ck("x1 ring[1] = 输出缓冲", d["x1"][1] == 0x1_16001200, hex(d["x1"][1]))
    ck("LR ring[1] = 0x1_1D2D1748（G2 链）", d["lr"][1] == G2_LR, hex(d["lr"][1]))
    ck("geom[1] = (0,0)（SDM10 stock 全 0）", d["geom"][1] == (0, 0), d["geom"][1])
    ck("class[1] = 1（x0==SDM10）", d["cls"][1] == 1, d["cls"][1])

    # ================= D) SDM10 + h1v3 字段 =================
    print("=== D) SDM10 + h1v3 canonical 字段 ===")
    h1 = bytearray(192)
    h1[0x8A], h1[0x8B], h1[0x8C], h1[0x8D], h1[0x8E] = 0x01, 0x00, 0x00, 0x01, 0x01
    struct.pack_into("<H", h1, 0xA2, 0x0008)
    struct.pack_into("<H", h1, 0xB0, 0x000D)
    h1[0xA0] = 0x0F
    uc = run(CAVE_VA, SDM10_VA, desc_va=SDM10_VA, desc=bytes(h1))
    d = dec(hole(uc))
    ck("geom lo = 0x%08x（+8E|+8A<<8）" % 0x00000101, d["geom"][1][0] == 0x00000101,
       hex(d["geom"][1][0]))
    ck("geom hi = 0x%08x（+8D|+A2<<8|+B0<<16|+A0<<24）" % 0x0F0D0801,
       d["geom"][1][1] == 0x0F0D0801, hex(d["geom"][1][1]))
    ck("class[1] = 1", d["cls"][1] == 1)

    # ================= E) 其它 SDM 槽 =================
    print("=== E) 其它 SDM 槽（id7/slot7）===")
    uc = run(CAVE_VA, ID7_VA, desc_va=ID7_VA)
    d = dec(hole(uc))
    ck("class[1] = 2（SDM 描述符页但非 SDM10）", d["cls"][1] == 2, d["cls"][1])
    ck("x0 ring[1] = id7 VA", d["x0"][1] == ID7_VA)

    # ================= F) 非 SDM 指针 =================
    print("=== F) 非 SDM 指针 ===")
    uc = run(CAVE_VA, NONSDM_VA)
    d = dec(hole(uc))
    ck("class[1] = 0（非 SDM）", d["cls"][1] == 0)
    ck("geom[1] = (0,0)（无 SDM 字段语义，全 0）", d["geom"][1] == (0, 0))

    # ================= G) 非法指针 =================
    print("=== G) 非法指针 x0=0（高 4bit≠0x11）===")
    uc = run(CAVE_VA, 0)
    d = dec(hole(uc))
    ck("不 deref：class[1]=0 / geom=0 / 仍计数", d["cls"][1] == 0 and d["geom"][1] == (0, 0)
       and d["count"] == 1)
    ck("x0 ring[1] = 0（非法指针照样记录）", d["x0"][1] == 0)

    # ================= H) 返回路径 =================
    print("=== H) 返回路径：0x983630 ret → x30 ===")
    uc = run(CAVE_VA, SDM10_VA, until=CALLER_PAGE + 0x748)
    ck("0x983630 的 ret 回到 x30=0x1_1D2D1748（G2 链）",
       uc.reg_read(UC_ARM64_REG_PC) == G2_LR, hex(uc.reg_read(UC_ARM64_REG_PC)))

    # ================= I) ring 绕环 =================
    print("=== I) ring 绕环：9 次 ===")
    uc = new_uc()
    uc.reg_write(UC_ARM64_REG_SP, SP0)
    uc.reg_write(UC_ARM64_REG_NZCV, ENTRY_NZCV)
    uc.reg_write(UC_ARM64_REG_X1, 0x1_16001200)
    uc.reg_write(UC_ARM64_REG_X30, G2_LR)
    descbuf = bytearray(192)
    uc.mem_write(SDM10_VA, bytes(descbuf))
    for k in range(1, 10):
        descbuf[0x8E] = k
        uc.mem_write(SDM10_VA, bytes(descbuf))
        uc.reg_write(UC_ARM64_REG_X0, SDM10_VA)
        uc.emu_start(CAVE_VA, COPY_VA)
    d = dec(hole(uc))
    ck("count=9 / idx=1", d["count"] == 9 and d["idx"] == 1, (d["count"], d["idx"]))
    ck("slot0 = 第 8 次（+8E=8）", d["geom"][0][0] & 0xFF == 8, d["geom"][0][0] & 0xFF)
    ck("slot1 = 第 9 次（+8E=9，最新）", d["geom"][1][0] & 0xFF == 9, d["geom"][1][0] & 0xFF)

    # ================= J) 洞写面 =================
    print("=== J) 洞写面 ===")
    uc = new_uc()
    uc.mem_write(HOLE_VA, bytes(0x2000))          # 洞全 0 重置
    uc.reg_write(UC_ARM64_REG_SP, SP0)
    uc.reg_write(UC_ARM64_REG_X0, SDM10_VA)
    uc.reg_write(UC_ARM64_REG_X1, 0x1_16001200)
    uc.reg_write(UC_ARM64_REG_X30, G2_LR)
    uc.emu_start(CAVE_VA, COPY_VA)
    h = hole(uc)
    lo = H0
    hi = H0 + HOLE_LEN
    win = bytes(uc.mem_read(HOLE_VA, 0x2000))
    ck("写面 0x%X..0x%X 内非零" % (lo, hi), any(h))
    ck("洞 0x%X 之前全零" % lo, not any(win[:lo]))
    ck("洞 0x%X 之后全零" % hi, not any(win[hi:]))
    ck("写面长度 = 0x130（%d）" % HOLE_LEN, HOLE_LEN == 0x130)

    print("\n=== 结果：PASS %d / FAIL %d ===" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


def dec_b(pc, word):
    assert (word & 0xFC000000) in (0x14000000, 0x94000000), hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def dec_b_site():
    """hook 新字（payload 尾 4B）解码目标。"""
    w = struct.unpack_from("<I", (HERE / "payload_new.bin").read_bytes(),
                           META["stage"]["new_total"] - 4)[0]
    imm = w & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return SITE_VA + (imm << 2)


if __name__ == "__main__":
    raise SystemExit(main())

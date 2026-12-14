#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_v63.py -- v6.3「End 前重填 PAS 描述符」兼容 v6.x 洞环境的修复包构建（纯离线）

◆ 真机裁决（537 §十九）：60p 链路（h1v3 +0x8E + E1 + E2）下 fill 写者正确把 PAS
描述符写进 cmd2 池记录（fill 后 +0x1C6C 非 0，70 次/60s），但 Begin 的
memset(record,0,0x22B8)（file 0xD3B518）在 fill 之后、End 之前清掉（Begin 前与 End 时门均 0）。
修复 = End 读取描述符前重填。

本包 = v5.9 已验证 cave 二进制**逐字节复用**，但把「fill thunk hook」一并打进本包
（v5.9 依赖 v5.6 预装，本包 4 desc 自足）：

  ① cave_fill_new  file 0x1B80（PA 0x4_1CA37B80，36B）——复用 v59 cave_fill.bin
     入口即 fill thunk：msg -> 洞 0xF00，fill_count++（0xF14），dc civac + dsb，尾 b 写者 0xD4BB90
  ② hook_fill      file 0x8CB1B0（PA 0x4_1D30D1B0）——原 78021214(b 0xD4BB90) → b cave_fill_new
  ③ cave_end_new   file 0x2400（PA 0x4_1CA38400，332B）——复用 v59 cave_end.bin
     保存寄存器 → magic/count/idx/rec/flags/msg_used → 守卫 → gate==0 时
     memcpy(record+0x1C68, msg, 0x120) → gate_after → 采样 → 恢复 → mov x9,#0x1C68 → b 原 next
  ④ hook_end       file 0xD40758（PA 0x4_1D776758）——**替换现有 v6.1 H6 hook（5e08cb17）**，
     新 b → cave_end_new。原 stock = mov x9,#0x1c68（098d83d2）

共 4 desc / NEW=376B（≤0x400）/ MB_FLAGS=1 / 窗1 洞 0x4_1A000000..0x4_1A002000。
v6.2 H8(0xD4BCD0)/H9(0xD3B514) 与本包站点不冲突，保持原样。

运行：.venv-mac/bin/python work/s9port/probe/v63/build_v63.py
"""
import hashlib
import json
import struct
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
APP = ROOT / "work" / "compress_pr_app.bin"
V59 = HERE.parent / "v59"
V59_JSON = json.loads((V59 / "build_v59.json").read_text())

# ---------------- 地址常量（file = VA - APP_VA；PA = VA + 0x3_00000000） ----------------
APP_VA = 0x1_1CA36000
APP_PA = 0x4_1CA36000
APP_SIZE = 36_160_000
APP_SHA256 = "75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333"

CAVE_FILL_FILE = 0x1B80          # 复用 v59 cave_fill.bin 落点（v5.6 原位）
CAVE_FILL_LIMIT = 0x80
CAVE_END_FILE = 0x2400           # 复用 v59 cave_end.bin 落点（stock 零区 0x2360..0x2F00）
CAVE_END_LIMIT = 0x180
CAVE_END_ZONE = (0x2360, 0x2F00)

HOOK_FILL_FILE = 0x8CB1B0        # fill thunk 入口（v6.3 首次 patch）
HOOK_FILL_STOCK = 0x14120278     # b #0xD4BB90（写者入口）
HOOK_END_FILE = 0xD40758         # End 描述符判定现场（v6.1 H6 hook 原位）
HOOK_END_STOCK = 0xD2838D09      # mov x9,#0x1c68
HOOK_END_PREV_V61 = 0x17CB085E   # v6.1 H6 已装 b（b 0x1_1CA388D0），现场期望之一
HOOK_END_NEXT_FILE = 0xD4075C    # add x0,x24,x9（原 next）
WRITER_FILE = 0xD4BB90           # 填充写者实现入口（cave_fill 尾 b 目标）
MEMCPY_VA_OFF = 0x10A4           # app memcpy veneer（写者 0xD4BCCC bl 同一目标）
REC_DESC_OFF = 0x1C68
REC_GATE_OFF = 0x1C6C

HOLE = dict(va=0x1_1A000000, pa=0x4_1A000000)
MSG_SLOT = 0xF00
FILL_COUNT = 0xF14

# 站点原字节上下文（◆ 镜像逐字断言）
HOOK_CTX_END = [
    (0xD40754, 0xF9004420, "str x0,[x1,#0x88]（前一条记录槽 +0x88）"),
    (0xD40758, 0xD2838D09, "mov x9,#0x1c68  <- hook_end 站点"),
    (0xD4075C, 0x8B090300, "add x0,x24,x9    <- 原 next"),
    (0xD40760, 0xB95C6F02, "ldr w2,[x24,#0x1c6c]"),
    (0xD40764, 0x7100005F, "cmp w2,#0"),
    (0xD40768, 0x9A9F1000, "csel x0,x0,xzr,ne"),
    (0xD4076C, 0xF9004820, "str x0,[x1,#0x90]"),
]
HOOK_CTX_FILL = [
    (0x8CB1A0, 0x1411FE90, "b #0xD4ABE0"),
    (0x8CB1A4, 0x00000000, "udf"),
    (0x8CB1AC, 0x00000000, "udf"),
    (0x8CB1B0, 0x14120278, "b #0xD4BB90  <- fill hook 站点（v6.3 patch）"),
    (0x8CB1B4, 0x00000000, "udf（原 next，不可达）"),
    (0x8CB1BC, 0x00000000, "udf"),
    (0x8CB1C0, 0x141203DC, "b #0xD4C130"),
]


# ---------------------------------------------------------------- 编解码
def enc_b(pc, target):
    assert pc & 3 == 0 and target & 3 == 0, (hex(pc), hex(target))
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x14000000 | (imm & 0x03FFFFFF)


def enc_bl(pc, target):
    imm = (target - pc) >> 2
    assert -(1 << 25) <= imm < (1 << 25), (hex(pc), hex(target), imm)
    return 0x94000000 | (imm & 0x03FFFFFF)


def dec_b_target(pc, word):
    assert (word & 0xFC000000) == 0x14000000, hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def dec_bl_target(pc, word):
    assert (word & 0xFC000000) == 0x94000000, hex(word)
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2)


def dec_adrp_target(pc, word):
    assert (word & 0x9F000000) == 0x90000000, hex(word)
    imm = (((word >> 5) & 0x7FFFF) << 2) | ((word >> 29) & 3)
    if imm & (1 << 20):
        imm -= 1 << 21
    return (pc & ~0xFFF) + (imm << 12)


# ---------------------------------------------------------------- cave 复用审计
def audit_cave(code, base_va, expected_tail, bl_expected=None):
    """对复用 cave 做指令级复核：所有 adrp 指洞页；尾 b = expected_tail；可选 bl。"""
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    insns = list(md.disasm(code, base_va))
    assert len(insns) * 4 == len(code), (len(insns), len(code))
    adrps, branches, texts = set(), [], []
    dc = dsb = 0
    sp_frame = 0
    for ins in insns:
        w = struct.unpack_from("<I", ins.bytes, 0)[0]
        texts.append("%s %s" % (ins.mnemonic, ins.op_str))
        if ins.mnemonic == "adrp":
            adrps.add(dec_adrp_target(ins.address, w))
        if ins.mnemonic in ("b", "bl"):
            branches.append((ins.address, ins.mnemonic, w))
        if ins.mnemonic == "dc":
            dc += 1
        if ins.mnemonic == "dsb":
            dsb += 1
        if ins.mnemonic == "stp" and "[sp, #-0xa0]!" in ins.op_str:
            sp_frame = 0xA0
    tail_addr, tail_mn, tail_w = branches[-1]
    assert tail_mn == "b" and dec_b_target(tail_addr, tail_w) == expected_tail, \
        (tail_mn, hex(dec_b_target(tail_addr, tail_w)), hex(expected_tail))
    if bl_expected is not None:
        bls = [(a, w) for a, mn, w in branches if mn == "bl"]
        assert len(bls) == 1 and dec_bl_target(bls[0][0], bls[0][1]) == bl_expected, bls
    return dict(insn=len(insns), code_len=len(code),
                adrp_pages=[hex(p) for p in sorted(adrps)],
                tail_b=hex(expected_tail),
                bl_target=hex(bl_expected) if bl_expected else None,
                dc_civac=dc, dsb=dsb, sp_frame=sp_frame, text=texts)


# ================================================================ 主流程
def main():
    img = APP.read_bytes()
    assert len(img) == APP_SIZE, len(img)
    sha = hashlib.sha256(img).hexdigest()
    assert sha == APP_SHA256, sha

    # ---- 1) 站点原字节 / 选址 stock 断言（◆ 镜像） ----
    for f, w, note in HOOK_CTX_END + HOOK_CTX_FILL:
        got = struct.unpack_from("<I", img, f)[0]
        assert got == w, "image drift @%#x: %#x vs %#x (%s)" % (f, got, w, note)
    assert not any(img[CAVE_FILL_FILE:CAVE_FILL_FILE + 0x40]), "cave_fill 落点非 stock 零"
    z0, z1 = CAVE_END_ZONE
    assert not any(img[z0:z1]), "cave_end 落点非 stock 零"

    # ---- 2) 复用 v59 二进制（sha256 门禁 + 指令级复核） ----
    fill = (HERE / "cave_fill.bin").read_bytes()
    end = (HERE / "cave_end.bin").read_bytes()
    assert len(fill) == 36 and len(end) == 332, (len(fill), len(end))
    assert hashlib.sha256(fill).hexdigest() == V59_JSON["caves"]["fill"]["sha256"], \
        "cave_fill.bin != v59 产物"
    assert hashlib.sha256(end).hexdigest() == V59_JSON["caves"]["end"]["sha256"], \
        "cave_end.bin != v59 产物"
    assert (V59 / "cave_fill.bin").read_bytes() == fill and (V59 / "cave_end.bin").read_bytes() == end

    cave_fill_va = APP_VA + CAVE_FILL_FILE
    cave_end_va = APP_VA + CAVE_END_FILE
    hook_fill_va = APP_VA + HOOK_FILL_FILE
    hook_end_va = APP_VA + HOOK_END_FILE
    hook_end_next_va = APP_VA + HOOK_END_NEXT_FILE
    writer_va = APP_VA + WRITER_FILE
    memcpy_va = APP_VA + MEMCPY_VA_OFF

    audit = dict(
        fill=audit_cave(fill, cave_fill_va, writer_va),
        end=audit_cave(end, cave_end_va, hook_end_next_va, bl_expected=memcpy_va))
    assert audit["fill"]["adrp_pages"] == [hex(HOLE["va"])], audit["fill"]
    assert audit["end"]["adrp_pages"] == [hex(HOLE["va"])], audit["end"]

    # ---- 3) 站点新字（b 目标） ----
    hook_fill_new = enc_b(hook_fill_va, cave_fill_va)
    assert dec_b_target(hook_fill_va, hook_fill_new) == cave_fill_va
    # stock 原 b 目标 = 写者入口（镜像交叉校验）
    assert dec_b_target(hook_fill_va, HOOK_FILL_STOCK) == writer_va, \
        hex(dec_b_target(hook_fill_va, HOOK_FILL_STOCK))

    hook_end_new = enc_b(hook_end_va, cave_end_va)
    assert dec_b_target(hook_end_va, hook_end_new) == cave_end_va
    # 与 v59 的 hook_end 新字交叉校验（站点与目标完全一致）
    v59_hook_end_new = int.from_bytes(bytes.fromhex(V59_JSON["hooks"]["end"]["new_le"]), "little")
    assert hook_end_new == v59_hook_end_new, (hex(hook_end_new), hex(v59_hook_end_new))
    # v6.1 H6 旧 b 交叉校验：b 0x1_1CA388D0
    assert dec_b_target(hook_end_va, HOOK_END_PREV_V61) == 0x1_1CA388D0, \
        hex(dec_b_target(hook_end_va, HOOK_END_PREV_V61))
    assert (HOOK_END_PREV_V61).to_bytes(4, "little").hex() == "5e08cb17"

    # ---- 4) 组包（4 desc；NEW <= 0x400） ----
    NEW = fill + hook_fill_new.to_bytes(4, "little") + end + hook_end_new.to_bytes(4, "little")
    descs = [
        dict(i=0, name="cave_fill", kind="cave_fill", file=CAVE_FILL_FILE,
             va=cave_fill_va, pa=APP_PA + CAVE_FILL_FILE, len=len(fill), src_off=0,
             stock_zero=True, prev_live_le=("00" * len(fill)),
             exp_gate="live ∈ {stock 全零, 本包 cave_fill.bin}（与 v5.9 字节相同）",
             note="复用 v59 cave_fill.bin；fill thunk 入口：msg->洞0xF00、fill_count++、尾 b 写者"),
        dict(i=1, name="hook_fill", kind="hook_fill", file=HOOK_FILL_FILE,
             va=hook_fill_va, pa=APP_PA + HOOK_FILL_FILE, len=4, src_off=len(fill),
             stock_zero=False, prev_live_le=HOOK_FILL_STOCK.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock 78021214, 本包 b}",
             note="file 0x8CB1B0 b 0xD4BB90 → b cave_fill_new"),
        dict(i=2, name="cave_end", kind="cave_end", file=CAVE_END_FILE,
             va=cave_end_va, pa=APP_PA + CAVE_END_FILE, len=len(end),
             src_off=len(fill) + 4, stock_zero=True, prev_live_le=("00" * len(end)),
             exp_gate="live ∈ {stock 全零, 本包 cave_end.bin}（与 v5.9 字节相同）",
             note="复用 v59 cave_end.bin；End 门==0 时 memcpy(rec+0x1C68,msg,0x120)"),
        dict(i=3, name="hook_end", kind="hook_end", file=HOOK_END_FILE,
             va=hook_end_va, pa=APP_PA + HOOK_END_FILE, len=4,
             src_off=len(fill) + 4 + len(end),
             stock_zero=False, prev_live_le=HOOK_END_PREV_V61.to_bytes(4, "little").hex(),
             exp_gate="live ∈ {stock 098d83d2, v6.1 H6 b 5e08cb17, 本包 b}",
             note="替换 v6.1 H6 hook：file 0xD40758 → b cave_end_new"),
    ]
    DESC = b"".join(struct.pack("<QII", d["pa"], d["len"], d["src_off"]) for d in descs)
    assert len(descs) == 4 and len(NEW) == sum(d["len"] for d in descs) == 376 <= 0x400
    for d in descs:
        assert d["pa"] == d["va"] + 0x3_00000000
        assert 0x4_10000000 <= d["pa"] < 0x4_30000000
        assert d["src_off"] + d["len"] <= len(NEW)

    (HERE / "payload_new.bin").write_bytes(NEW)
    (HERE / "payload_desc.bin").write_bytes(DESC)

    meta = dict(
        version="v6.3", name="End 读取前重填 PAS 描述符（适配 v6.x 洞环境）",
        date="2026-12-10", offline=True,
        note="纯离线构建：只读 work/compress_pr_app.bin 与 v59 已验证 cave 二进制；未连相机/未碰 USB/未跑 gate",
        question="h1v3+E1+E2 下 fill 已写描述符但被 Begin memset(0x22B8) 清掉 ⇒ End 读前重填，"
                 "使 End 输出非 NULL param+0x90（判据链 END_GATE_OPEN→PAS事件→PD环有效槽）",
        app=dict(path="work/compress_pr_app.bin", size=APP_SIZE, sha256=sha,
                 va=hex(APP_VA), pa=hex(APP_PA),
                 note="file = VA - APP_VA；PA = VA + 0x3_00000000"),
        caves=dict(
            fill=dict(file=CAVE_FILL_FILE, va=hex(cave_fill_va), pa=hex(APP_PA + CAVE_FILL_FILE),
                      len=len(fill), insn=audit["fill"]["insn"], limit=hex(CAVE_FILL_LIMIT),
                      sha256=hashlib.sha256(fill).hexdigest(),
                      source="work/s9port/probe/v59/cave_fill.bin（逐字节复用）",
                      site="v5.6 fill cave 原位（hook file 0x8CB1B0 原 b 0xD4BB90）"),
            end=dict(file=CAVE_END_FILE, va=hex(cave_end_va), pa=hex(APP_PA + CAVE_END_FILE),
                     len=len(end), insn=audit["end"]["insn"], limit=hex(CAVE_END_LIMIT),
                     sha256=hashlib.sha256(end).hexdigest(),
                     source="work/s9port/probe/v59/cave_end.bin（逐字节复用）",
                     stock_zero_span=[hex(CAVE_END_ZONE[0]), hex(CAVE_END_ZONE[1])]),
        ),
        hooks=dict(
            fill=dict(name="fill_thunk_entry", file=HOOK_FILL_FILE,
                      site_va=hex(hook_fill_va), site_pa=hex(APP_PA + HOOK_FILL_FILE),
                      orig_word=hex(HOOK_FILL_STOCK),
                      orig_le=HOOK_FILL_STOCK.to_bytes(4, "little").hex(),
                      orig_asm="b #0xD4BB90（写者入口）",
                      prev_live_le=HOOK_FILL_STOCK.to_bytes(4, "little").hex(),
                      prev_live_note="v6.x 不 patch 本站点 ⇒ live 期望 stock 78021214",
                      new_word=hex(hook_fill_new),
                      new_le=hook_fill_new.to_bytes(4, "little").hex(),
                      new_asm="b #%#x" % cave_fill_va,
                      target_va=hex(cave_fill_va),
                      next_file=HOOK_FILL_FILE + 4,
                      next_va=hex(hook_fill_va + 4),
                      next_word=hex(struct.unpack_from("<I", img, HOOK_FILL_FILE + 4)[0]),
                      context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in HOOK_CTX_FILL],
                      replay_mode="none（hook 不重放；cave 尾 b 写者 = 原 b 语义等价）"),
            end=dict(name="end_pas_desc_gate", file=HOOK_END_FILE,
                     site_va=hex(hook_end_va), site_pa=hex(APP_PA + HOOK_END_FILE),
                     orig_word=hex(HOOK_END_STOCK),
                     orig_le=HOOK_END_STOCK.to_bytes(4, "little").hex(),
                     orig_asm="mov x9, #0x1c68",
                     prev_live_le=HOOK_END_PREV_V61.to_bytes(4, "little").hex(),
                     prev_live_note="v6.1 H6 已装 b → cave 0x1CA388D0（本包替换）",
                     new_word=hex(hook_end_new),
                     new_le=hook_end_new.to_bytes(4, "little").hex(),
                     new_asm="b #%#x" % cave_end_va,
                     target_va=hex(cave_end_va),
                     next_file=HOOK_END_NEXT_FILE, next_va=hex(hook_end_next_va),
                     next_word=hex(struct.unpack_from("<I", img, HOOK_END_NEXT_FILE)[0]),
                     context=[dict(file=hex(f), word=hex(w), note=n) for f, w, n in HOOK_CTX_END],
                     replay_mode="none（hook 不重放原指令；cave 尾以语义 mov x9,#0x1c68 + b 原 next 等价）"),
        ),
        hole=dict(va=hex(HOLE["va"]), pa=hex(HOLE["pa"]),
                  write_range=[0xF00, 0x1000],
                  layout=[
                      dict(off="0xF00", size=8, writer="cave_fill", field="msg",
                           note="最新 fill 消息指针全局槽（cave_end 读）"),
                      dict(off="0xF08", size=4, writer="cave_end", field="magic=0xC9C9"),
                      dict(off="0xF0C", size=4, writer="cave_end", field="count++（idx=count&7）"),
                      dict(off="0xF10", size=4, writer="cave_end", field="idx"),
                      dict(off="0xF14", size=4, writer="cave_fill", field="fill_count++"),
                      dict(off="0xF20..0xF3F", size=32, writer="cave_end",
                           field="flags[8] u32：bit0=本样本执行 memcpy"),
                      dict(off="0xF40..0xF7F", size=64, writer="cave_end", field="rec[8] u64 = x24"),
                      dict(off="0xF80..0xF9F", size=32, writer="cave_end",
                           field="gate_before[8] u32 = u32[x24+0x1C6C]"),
                      dict(off="0xFA0..0xFBF", size=32, writer="cave_end",
                           field="gate_after[8] u32 = u32[x24+0x1C6C]"),
                      dict(off="0xFC0..0xFFF", size=64, writer="cave_end", field="msg_used[8] u64"),
                  ],
                  reuse_v6x=[
                      dict(off="0x1100", writer="v6.0/v6.1 H2", field="CE 配置写 magic=0xD2D2/count/x30/x8/x20"),
                      dict(off="0x1400", writer="v6.0/v6.1 H5", field="PD 发布 magic=0xD5D5/count/x30/x0"),
                      dict(off="0x1500", writer="v6.1 H6（本 boot 已被本包 hook 替换 ⇒ 不再更新）",
                           field="旧 End 采样 magic=0xD6D6；只作历史对照"),
                  ]),
        addresses=dict(
            writer=dict(file=WRITER_FILE, va=hex(writer_va)),
            memcpy_veneer=dict(file=MEMCPY_VA_OFF, va=hex(memcpy_va),
                               note="app memcpy veneer（写者 0xD4BCCC bl 同一目标）"),
            record_desc_off=REC_DESC_OFF, record_gate_off=REC_GATE_OFF,
            msg_runtime_sample="0x1_16EA62D8（v5.6/v5.7 实测）",
            # ---- read_v63 live 判据地址（◆ 见 work/s9port/open/deep_ring_format.md §6） ----
            evt_a6654=dict(va="0x1_160B6654", pa="0x4_160B6654"),
            evt_a6658=dict(va="0x1_160B6658", pa="0x4_160B6658",
                           note="bit1=J1（PAS/PD 使能事件）"),
            ctx=dict(va="0x1_15C0C1E0", pa="0x4_15C0C1E0",
                     note="+0x6C=key 帧号；+0x08=PD 帧序号"),
            pdobj=dict(va="0x1_15C893D8", pa="0x4_15C893D8",
                       note="+0x98=测量状态（→6=有 PD）；+0xC0=lookup 到的 slot 指针"),
            pd_ring=dict(base_va="0x1_0FD61E18", base_pa="0x4_0FD61E18",
                         idx_va="0x1_15C8898C", idx_pa="0x4_15C8898C",
                         base_ptr_pa="0x4_1CDB3EC8", idx_ptr_pa="0x4_1CDB3EC0",
                         slots=16, stride=0x96B8,
                         slot_layout=dict(valid_u8=0, seq_u8=1, key_u32=4,
                                          result_tables=[0xC, 0x30BC]),
                         note="valid 只由 0x37DCD0 置 1；禁止 u32/u64!=0 判 valid"),
            dedupe=dict(va="0x1_0FA3B424", pa="0x4_0FA3B424",
                        note="最后一次成功入环的 frame+0xAC"),
        ),
        audit=audit,
        stage=dict(ndesc=len(descs), new_total=len(NEW), flags=1,
                   win0=[hex(0x4_10000000), hex(0x4_30000000)],
                   win1=[hex(HOLE["pa"]), hex(HOLE["pa"] + 0x2000)],
                   descs=descs, desc_hex=DESC.hex(),
                   new_sha256=hashlib.sha256(NEW).hexdigest(),
                   gate_note="stage_v63.py：默认 EXP=live；--min cave EXP=全零、只读 2 个 hook 现场"),
        judge=dict(
            codes=["REFILL_NOT_RUN", "REFILL_RAN", "END_GATE_OPEN", "EVENT_ON", "PD_RING_VALID"],
            primary=["END_GATE_OPEN：End 时 gate_before 已非 0（描述符本轮存活，无需重填）",
                     "REFILL_RAN：任一有效样本 flags bit0=1 或 gate_after != 0（重填生效）",
                     "REFILL_NOT_RUN：cave_end 跑过但无任何重填（看 msg/fill_count/守卫）"],
            flags=["EVENT_ON = A6658 bit1=1 或 A6654 非 0",
                   "PD_RING_VALID = PD 环前 4 槽任一 valid_u8==1（且 key 匹配 ctx+0x6C ⇒ PD_DATA）"],
            chain="END_GATE_OPEN → EVENT_ON → PD_RING_VALID/PD_DATA"),
    )
    (HERE / "build_v63.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("=== v6.3 build OK ===")
    print("  cave_fill file %#06x len %dB insn %d  sha %s" %
          (CAVE_FILL_FILE, len(fill), audit["fill"]["insn"],
           hashlib.sha256(fill).hexdigest()[:16]))
    print("  cave_end  file %#06x len %dB insn %d  sha %s" %
          (CAVE_END_FILE, len(end), audit["end"]["insn"],
           hashlib.sha256(end).hexdigest()[:16]))
    print("  hook_fill %#08x: %s -> %s  (LE %s)" %
          (HOOK_FILL_FILE, HOOK_FILL_STOCK.to_bytes(4, 'little').hex(),
           hook_fill_new.to_bytes(4, "little").hex(), hook_fill_new.to_bytes(4, "little").hex()))
    print("  hook_end  %#08x: %s -> %s  (LE %s)" %
          (HOOK_END_FILE, HOOK_END_STOCK.to_bytes(4, 'little').hex(),
           hook_end_new.to_bytes(4, "little").hex(), hook_end_new.to_bytes(4, "little").hex()))
    print("  NEW=%dB descs=%d NEW sha=%s" %
          (len(NEW), len(descs), hashlib.sha256(NEW).hexdigest()[:16]))
    print("  DESC=%s" % DESC.hex())
    print("  WIN0 0x4_10000000..0x4_30000000 / WIN1 0x4_1A000000..0x4_1A002000 / MB_FLAGS=1")


if __name__ == "__main__":
    main()

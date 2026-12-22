#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v71.py -- v7.1 修正版只读探针：读洞 / 状态向量 / 判读（审计 §4.4 矩阵）

核心修正（审计 §3 / 任务硬断言）：
  1) PD 数据一律 **PD_CTX 绝对地址**：帧号 PA 0x4_15C0C1E8、key PA 0x4_15C0C24C、
     主数据 PA 0x4_15C1708C（模块常量 PD_SEQ_PA 等，self-test 强制
     pd_seq_addr != STATS_CTX0+8 = 0x4_17CDA700）。
  2) CE_WRITES/B4 只有在 ce_write 计数>0 时才可能出现在 verdict 中。
  3) 视频判据只用 fill LR==0x89E930 / G2 LR==0x89C43C；静照（0x8B4984）/其它 LR
     计数>0 不得使视频判据为真。
  4) StatPas 入口>0 且 门后=0 且 RECORD +0xC98/+0xCA4=0 ⇒ STATPAS_EARLY_RETURN（不是 B4）。
  5) 正对照未活 ⇒ 目标结论 INCONCLUSIVE（--compare 强制）。
  6) JSON 必含 raw / boot_nonce / probe_hash / mode / patch_state。
  7) `--out` 真实可用（v7.0 缺该参数的 bug 已修）。

判读矩阵（审计 §4.4）：
  正对照未活                → INCONCLUSIVE
  目标 SDM/h/v 不符          → MODE_MISMATCH（只修应用流程）
  视频路径未确认(LR)         → VIDEO_PATH_UNCONFIRMED（INCONCLUSIVE）
  StatPas 视频入口=0         → STATPAS_ENTRY_ZERO
  入口>0、门后=0、record=0   → STATPAS_EARLY_RETURN
  门后>0、CE 写点=0          → STATPAS_GATE_CE_BLOCKED
  CE 写点>0、PD+8 不增/AEAC 不变 → B4_CE_WRITES_NO_PD_DATA
  PD+8 增、环无匹配槽        → PD_SEQ_ADVANCE_RING_INVALID
  环匹配、pdobj+0xC0 NULL    → RING_KEY_AF_LIFECYCLE
  pdobj+0xC0 非 NULL、AF 门不执行 → AF_CONSUME_PRECONDITION

用法：
  .venv-mac/bin/python work/s9port/probe/v71/read_v71.py --self-test
  .venv-mac/bin/python work/s9port/probe/v71/read_v71.py --role control \
      --patch-state stock --label apsc60 --out /tmp/apsc60.json --raw
  .venv-mac/bin/python work/s9port/probe/v71/read_v71.py --role target \
      --patch-state h1v3+E1+E2 --label ff60 --out /tmp/ff60.json
  .venv-mac/bin/python work/s9port/probe/v71/read_v71.py \
      --compare /tmp/apsc60.json /tmp/ff60.json
"""
import argparse
import hashlib
import json
import struct
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "work" / "ctl"))
sys.path.insert(0, str(ROOT / "work" / "el3warm"))

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v71.json").read_text())
APP = ROOT / "work" / "compress_pr_app.bin"

# ---------------- 强制地址常量（禁止从 STATS_CTX 推导 PD） ----------------
APP_VA = int(META["app"]["va"], 16)
APP_PA = int(META["app"]["pa"], 16)
PD_SEQ_PA = int(META["objects"]["pd_seq"]["pa"], 16)      # 0x4_15C0C1E8
PD_KEY_PA = int(META["objects"]["pd_key"]["pa"], 16)      # 0x4_15C0C24C
PD_AEAC_PA = int(META["objects"]["pd_data"]["pa"], 16)    # 0x4_15C1708C
STATS_CTX0_PA = int(META["objects"]["stats_ctx0"]["pa"], 16)
STATS_CTX0_PLUS8_PA = int(META["objects"]["stats_ctx0_plus8_pa"], 16)
PD_RING_PA = int(META["objects"]["pd_ring"]["pa"], 16)
PD_RING_STRIDE = int(META["objects"]["pd_ring"]["stride"], 16)
PD_RING_SLOTS = int(META["objects"]["pd_ring"]["slots"])
PDOBJ_PA = int(META["objects"]["pdobj"]["pa"], 16)
LASTSDM_PA = int(META["objects"]["last_sdm"]["pa"], 16)
GEOM_PUB_PA = int(META["objects"]["geom_pub"]["pa"], 16)
AEAC_SENTINELS = [int(x, 16) for x in META["addresses"]["aeac_sentinels"]]

HOLE_PA = int(META["hole"]["pa"], 16)
CAVE_PA = int(META["caves"]["merged"]["pa"], 16)
CAVE_CODE = (HERE / "cave_code_only.bin").read_bytes()
CAVE_PAYLOAD = (HERE / "cave_merged.bin").read_bytes()
CAVE_CODE_LEN = int(META["caves"]["merged"]["code_len"])
NONCE_OFF = int(META["caves"]["merged"]["nonce_off"])
NONCE_LEN = int(META["caves"]["merged"]["nonce_len"])
BEGIN, END = META["hole"]["read_range"]
PROBE_HASH = META["probe_hash"]

_SLOTS = META["hole"].get("slots")
if not _SLOTS:
    raise SystemExit("build_v71.json 缺 hole.slots（旧构建）⇒ 先跑 build_v71.py；"
                     "禁止用硬编码布局静默读新包")


def _spec(name, required):
    s = _SLOTS[name]
    d = dict(magic=int(s["magic"], 16))
    if "slot0" in s:
        d["slot0"] = int(s["slot0"], 16)
        d["slot_size"] = int(s["slot_size"], 16)
        d["fields"] = {f["name"]: (int(f["off"], 16), int(f["width"]))
                       for f in s["fields"]}
        missing = [r for r in required if r not in d["fields"]]
        if missing:
            raise SystemExit("hole.slots[%s] 缺字段 %s" % (name, missing))
    else:
        d["ring"] = int(s["ring"], 16)
        d["ring_len"] = int(s.get("ring_len", 4))
    return d


H1D = _spec("statpas_entry", ["x0", "lr", "rec", "c98", "ca4", "cb0", "cbc", "b64",
                              "pd_seq", "pd_key", "pd_aeac", "event", "pdobj98",
                              "pdobj_c0", "pdobj9c"])
H2D = _spec("gate_after", ["desc", "strip", "busy"])
H3D = _spec("ce_write", ["lr", "x1", "pd_pixel", "idx"])
H4D = _spec("af_pd", ["w20", "pd_seq", "pd_key", "pd_aeac", "pdobj98", "pdobj_c0",
                      "pdobj9c"])
H5D = _spec("mode_ident", ["w20", "sdm_ptr", "h", "v", "x22", "x22_4", "esm"])
H6D = _spec("fill_lr", ["lr"])
H7D = _spec("g2_lr", ["lr"])
MAGIC = {k: int(v) for k, v in {
    "statpas_entry": 0x1001, "gate_after": 0x1002, "ce_write": 0x1003,
    "af_pd": 0x1004, "mode_ident": 0x1005, "fill_lr": 0x1006, "g2_lr": 0x1007}.items()}
IDX_MASK = 3

LR_STATPAS_CALLERS = [int(x, 16) for x in META["addresses"]["lr_statpas_callers"]]
LR_FILL_VIDEO = int(META["addresses"]["lr_fill_video"], 16)
LR_FILL_STILL = int(META["addresses"]["lr_fill_still"], 16)
LR_G2_VIDEO = int(META["addresses"]["lr_g2_video"], 16)
LR_G2_OTHER = int(META["addresses"]["lr_g2_other"], 16)
EXPECT_SDM = {k: int(v) for k, v in META["addresses"]["expect_sdm"].items()}

SDM_PTR_TABLE_FILE = int(META["addresses"]["sdm_ptr_table_file"], 16)
SDM_STRUCT_STEP = int(META["addresses"]["sdm_struct_step"], 16)


class Err(Exception):
    pass


# ================================================================ 读侧工具
def lr_file(lr_va):
    if lr_va is None:
        return None
    f = lr_va - APP_VA
    return f if 0 <= f < 0x10000000 else None


def lab_statpas(lr_va):
    f = lr_file(lr_va)
    if f in LR_STATPAS_CALLERS:
        return "StatPas调用者(%#x)" % f
    return "其它(%s)" % ("非app段" if f is None else hex(f))


def lab_fill(lr_va):
    f = lr_file(lr_va)
    if f == LR_FILL_VIDEO:
        return "视频(0x89E930)"
    if f == LR_FILL_STILL:
        return "静照(0x8B4984)"
    return "其它(%s)" % ("非app段" if f is None else hex(f))


def lab_g2(lr_va):
    f = lr_file(lr_va)
    if f == LR_G2_VIDEO:
        return "视频(0x89C43C)"
    if f == LR_G2_OTHER:
        return "其它(0x8ABECC)"
    return "未分类(%s)" % ("非app段" if f is None else hex(f))


def is_fill_video(lr_va):
    return lr_file(lr_va) == LR_FILL_VIDEO


def is_g2_video(lr_va):
    return lr_file(lr_va) == LR_G2_VIDEO


def sdm_id_from_ptr(ptr_va):
    """采样到的 SDM 结构 VA → SDM id（离线 app 镜像指针表 0x20C4320 精确匹配）。"""
    img = _app_image()
    for i in range(24):
        off = SDM_PTR_TABLE_FILE + i * 16
        if off + 16 > len(img):
            break
        idv, _pad, p = struct.unpack_from("<IIQ", img, off)
        if p == ptr_va:
            return idv, (p - APP_VA)  # id, SDM slot file
    return None, None


_APP_CACHE = {}


def _app_image():
    if "img" not in _APP_CACHE:
        _APP_CACHE["img"] = APP.read_bytes()
    return _APP_CACHE["img"]


# ================================================================ 解码
def _hdr(raw, off):
    """单字头：magic<<16 | count16。返回 (magic, count, overflow)。"""
    w = struct.unpack_from("<I", raw, off - BEGIN)[0]
    magic, count = w >> 16, w & 0xFFFF
    return magic, count, False


def _u32(raw, off):
    return struct.unpack_from("<I", raw, off - BEGIN)[0]


def _u64(raw, off):
    return struct.unpack_from("<Q", raw, off - BEGIN)[0]


def used_slots(count):
    if count <= 0:
        return []
    return sorted({k & IDX_MASK for k in range(1, min(count, 4) + 1)})


def decode(raw):
    assert len(raw) == END - BEGIN, (len(raw), END - BEGIN)
    d = {k: dict(slots=[], magic=None, count=0) for k in ("h1", "h2", "h3", "h4", "h5")}
    d.update({k: dict(ring=[], magic=None, count=0) for k in ("h6", "h7")})
    for key, spec in (("h1", H1D), ("h2", H2D), ("h3", H3D), ("h4", H4D),
                      ("h5", H5D), ("h6", H6D), ("h7", H7D)):
        d[key]["magic"], d[key]["count"], _ = _hdr(raw, spec["magic"])
        if "slot0" in spec:
            d[key]["slots"] = _site_slots(raw, spec, d[key]["count"])
        else:
            d[key]["ring"] = [_u64(raw, spec["ring"] + 8 * i)
                              for i in range(spec["ring_len"])]
    return d


def _site_slots(raw, spec, count):
    """按 build_v71.json hole.slots 的唯一布局解码（禁止读侧另写一套偏移）。"""
    out = []
    for s in used_slots(count):
        b = spec["slot0"] + spec["slot_size"] * s
        rec = dict(slot=s)
        for name, (off, w) in spec["fields"].items():
            rec[name] = _u64(raw, b + off) if w == 8 else _u32(raw, b + off)
        out.append(rec)
    return out


def _order_by_ring(count, slots):
    """按 cave 写序（hit count 递增）排序，返回 [oldest..newest]。"""
    if count <= 0:
        return []
    n = min(count, 4)
    by = {x["slot"]: x for x in slots}
    out = []
    for j in range(n - 1, -1, -1):
        s = (count - j) & IDX_MASK
        if s in by:
            out.append(by[s])
    return out


def distributions(d):
    h1 = d["h1"]
    slots = h1["slots"]
    lrs = [x["lr"] for x in slots]
    return dict(
        h1=dict(count=h1["count"], magic=h1["magic"],
                lr=Counter((lr, lab_statpas(lr)) for lr in lrs),
                x0=Counter(x["x0"] for x in slots),
                rec=Counter(x["rec"] for x in slots),
                c98=Counter(x["c98"] for x in slots), ca4=Counter(x["ca4"] for x in slots),
                cb0=Counter(x["cb0"] for x in slots), cbc=Counter(x["cbc"] for x in slots),
                b64=Counter(x["b64"] for x in slots),
                pd_seq=Counter(x["pd_seq"] for x in slots),
                pd_key=Counter(x["pd_key"] for x in slots),
                pd_aeac=Counter(x["pd_aeac"] for x in slots),
                event=Counter(x["event"] for x in slots),
                pdobj98=Counter(x["pdobj98"] for x in slots),
                pdobj_c0=Counter(x["pdobj_c0"] for x in slots),
                pdobj9c=Counter(x["pdobj9c"] for x in slots)),
        h2=dict(count=d["h2"]["count"], magic=d["h2"]["magic"],
                desc=Counter(x["desc"] for x in d["h2"]["slots"]),
                strip=Counter(x["strip"] for x in d["h2"]["slots"]),
                busy=Counter(x["busy"] for x in d["h2"]["slots"])),
        h3=dict(count=d["h3"]["count"], magic=d["h3"]["magic"],
                lr=Counter(x["lr"] for x in d["h3"]["slots"]),
                x1=Counter(x["x1"] for x in d["h3"]["slots"]),
                pd_pixel=Counter(x["pd_pixel"] for x in d["h3"]["slots"]),
                idx=Counter(x["idx"] for x in d["h3"]["slots"])),
        h4=dict(count=d["h4"]["count"], magic=d["h4"]["magic"],
                w20=Counter(x["w20"] for x in d["h4"]["slots"]),
                pd_seq=Counter(x["pd_seq"] for x in d["h4"]["slots"]),
                pd_aeac=Counter(x["pd_aeac"] for x in d["h4"]["slots"]),
                pdobj98=Counter(x["pdobj98"] for x in d["h4"]["slots"]),
                pdobj_c0=Counter(x["pdobj_c0"] for x in d["h4"]["slots"]),
                pdobj9c=Counter(x["pdobj9c"] for x in d["h4"]["slots"])),
        h5=dict(count=d["h5"]["count"], magic=d["h5"]["magic"],
                w20=Counter(x["w20"] for x in d["h5"]["slots"]),
                sdm_ptr=Counter(x["sdm_ptr"] for x in d["h5"]["slots"]),
                h=Counter(x["h"] for x in d["h5"]["slots"]),
                v=Counter(x["v"] for x in d["h5"]["slots"]),
                x22_4=Counter(x["x22_4"] for x in d["h5"]["slots"]),
                esm=Counter(x["esm"] for x in d["h5"]["slots"])),
        h6=dict(count=d["h6"]["count"], magic=d["h6"]["magic"],
                lr=Counter((lr, lab_fill(lr)) for lr in d["h6"]["ring"] if lr)),
        h7=dict(count=d["h7"]["count"], magic=d["h7"]["magic"],
                lr=Counter((lr, lab_g2(lr)) for lr in d["h7"]["ring"] if lr)),
    )


# ================================================================ 状态向量
def video_lr_stats(d):
    """只用 fill LR=0x89E930 / G2 LR=0x89C43C 出视频计数（审计 §3.3）。"""
    fill_video = sum(1 for lr in d["h6"]["ring"] if lr and is_fill_video(lr))
    fill_still = sum(1 for lr in d["h6"]["ring"] if lr and lr_file(lr) == LR_FILL_STILL)
    fill_other = sum(1 for lr in d["h6"]["ring"] if lr and not is_fill_video(lr)
                     and lr_file(lr) != LR_FILL_STILL)
    g2_video = sum(1 for lr in d["h7"]["ring"] if lr and is_g2_video(lr))
    g2_other = sum(1 for lr in d["h7"]["ring"] if lr and lr_file(lr) == LR_G2_OTHER)
    g2_uncl = sum(1 for lr in d["h7"]["ring"] if lr and not is_g2_video(lr)
                  and lr_file(lr) != LR_G2_OTHER)
    return dict(fill_video=fill_video, fill_still=fill_still, fill_other=fill_other,
                g2_video=g2_video, g2_other=g2_other, g2_unclassified=g2_uncl)


def pd_analysis(d):
    """PD_CTX 绝对地址字段：帧号递增性 + AEAC 哨兵比较（审计 §3.8 / 硬断言 8）。"""
    h1 = _order_by_ring(d["h1"]["count"], d["h1"]["slots"])
    h4 = _order_by_ring(d["h4"]["count"], d["h4"]["slots"])
    seq = [x["pd_seq"] for x in h1] + [x["pd_seq"] for x in h4]
    seq_h1 = [x["pd_seq"] for x in h1]
    seq_h4 = [x["pd_seq"] for x in h4]
    aeac = [x["pd_aeac"] for x in h1] + [x["pd_aeac"] for x in h4]
    keys = Counter([x["pd_key"] for x in h1] + [x["pd_key"] for x in h4])
    pd_key = keys.most_common(1)[0][0] if keys else 0

    def _per_site(seqs):
        """同对象（同站点对象）按写序非降且出现不同值 ⇒ 递增。"""
        if len(seqs) < 2:
            return False, False
        nd = all(seqs[i + 1] >= seqs[i] for i in range(len(seqs) - 1))
        return nd, (nd and len(set(seqs)) > 1)
    h1_nd, h1_adv = _per_site(seq_h1)
    h4_nd, h4_adv = _per_site(seq_h4)
    distinct = sorted(set(seq))
    nondecreasing = h1_nd or h4_nd
    advance = h1_adv or h4_adv
    aeac_left = any(v not in AEAC_SENTINELS for v in aeac)
    aeac_sentinel_only = bool(aeac) and not aeac_left
    c0s = [x["pdobj_c0"] for x in h1] + [x["pdobj_c0"] for x in h4]
    p98 = [x["pdobj98"] for x in h1] + [x["pdobj98"] for x in h4]
    return dict(pd_key=pd_key, pd_seq_samples=seq, pd_seq_h1=seq_h1,
                pd_seq_h4=seq_h4, pd_seq_h1_advance=h1_adv, pd_seq_h4_advance=h4_adv,
                pd_seq_distinct=distinct, pd_seq_nondecreasing=nondecreasing,
                pd_seq_advance=advance, aeac_samples=aeac,
                aeac_left_sentinel=aeac_left, aeac_sentinel_only=aeac_sentinel_only,
                pdobj_c0_samples=c0s, pdobj_c0_nonnull=any(v != 0 for v in c0s),
                pdobj98_samples=p98, pdobj98_is6=any(v == 6 for v in p98))


def mode_analysis(d):
    h5 = d["h5"]
    slots = _order_by_ring(h5["count"], h5["slots"])
    out = dict(samples=[], sdm=None, h=None, v=None, w20=None, x22_4=None, esm=None)
    if not slots:
        return out
    last = slots[-1]
    sdm, slot_file = sdm_id_from_ptr(last["sdm_ptr"])
    out.update(sdm=sdm, sdm_slot_file=(hex(slot_file) if slot_file is not None else None),
               h=last["h"], v=last["v"], w20=last["w20"], x22_4=last["x22_4"],
               esm=last["esm"], sdm_ptr=hex(last["sdm_ptr"]))
    for x in slots:
        sid, sf = sdm_id_from_ptr(x["sdm_ptr"])
        out["samples"].append(dict(sdm=sid, sdm_slot_file=(hex(sf) if sf is not None else None),
                                   h=x["h"], v=x["v"], w20=x["w20"], x22_4=x["x22_4"],
                                   esm=x["esm"]))
    return out


def status_vector(d, dist, raw, gate, boot_nonce, meta_extra):
    vs = video_lr_stats(d)
    pd = pd_analysis(d)
    mode = mode_analysis(d)
    return dict(
        boot_id=boot_nonce,
        probe_hash=PROBE_HASH,
        meta=meta_extra,
        gate=gate,
        counts=dict(
            statpas=d["h1"]["count"],
            statpas_lr_known=sum(v for (lr, lab), v in dist["h1"]["lr"].items()
                                 if lab.startswith("StatPas调用者")),
            gate_after=d["h2"]["count"],
            ce_write=d["h3"]["count"],
            af_pd=d["h4"]["count"],
            af_pd_gate_nonzero=sum(1 for x in d["h4"]["slots"] if x["w20"] != 0),
            mode_ident=d["h5"]["count"],
            fill=d["h6"]["count"],
            g2=d["h7"]["count"]),
        video_lr=vs,
        pd=pd,
        mode=mode,
        record=dict(rec=[hex(x["rec"]) for x in d["h1"]["slots"]],
                    c98=[x["c98"] for x in d["h1"]["slots"]],
                    ca4=[x["ca4"] for x in d["h1"]["slots"]],
                    cb0=[x["cb0"] for x in d["h1"]["slots"]],
                    cbc=[x["cbc"] for x in d["h1"]["slots"]],
                    b64=[x["b64"] for x in d["h1"]["slots"]]),
        ce=dict(pd_pixel=[x["pd_pixel"] for x in d["h3"]["slots"]],
                strip_idx=[x["idx"] for x in d["h3"]["slots"]],
                pas_strip=[x["strip"] for x in d["h2"]["slots"]],
                pas_busy=[x["busy"] for x in d["h2"]["slots"]]),
        raw_hex=raw.hex(),
    )


# ================================================================ 判读
def magic_ok(d):
    bad = []
    for key, name in (("h1", "statpas_entry"), ("h2", "gate_after"), ("h3", "ce_write"),
                      ("h4", "af_pd"), ("h5", "mode_ident"),
                      ("h6", "fill_lr"), ("h7", "g2_lr")):
        if d[key]["count"] > 0 and d[key]["magic"] != MAGIC[name]:
            bad.append((name, hex(d[key]["magic"])))
    return bad


def judge_control(d, dist, sv):
    """正对照判活（APS-C 1080p59.94 / SDM13 / h=1）。fill 命中**不是**存活条件。"""
    reasons = []
    blind = magic_ok(d)
    if blind:
        return dict(code="PROBE_BLIND", alive=False,
                    reasons=["magic 与 count 不一致：%s" % blind])
    vs = sv["video_lr"]
    video_confirmed = (vs["g2_video"] + vs["fill_video"]) > 0
    if not video_confirmed:
        reasons.append("视频 LR 计数=0（fill 0x89E930=%d / G2 0x89C43C=%d）：本轮无视频路径"
                       % (vs["fill_video"], vs["g2_video"]))
    mode = sv["mode"]
    mode_ok = (mode["sdm"] == EXPECT_SDM["control"] and mode["h"] == 1)
    if not mode_ok:
        reasons.append("模式不符：SDM=%s h=%s（期望 SDM13/h1；APS-C 1080p59.94）"
                       % (mode["sdm"], mode["h"]))
    statpas_ok = sv["counts"]["statpas"] > 0
    if not statpas_ok:
        reasons.append("StatPas 入口计数=0")
    gate_ok = sv["counts"]["gate_after"] > 0
    if not gate_ok:
        reasons.append("StatPas 门后计数=0（正对照应越过 C98/CA4 门）")
    alive = video_confirmed and mode_ok and statpas_ok and gate_ok
    if alive:
        reasons.append("视频 LR 确认 + 模式 SDM13/h1 + StatPas 入口/门后>0 ⇒ 对照存活")
    return dict(code="CONTROL_ALIVE" if alive else "CONTROL_NOT_ALIVE",
                alive=alive, video_confirmed=video_confirmed, mode_ok=mode_ok,
                statpas_ok=statpas_ok, gate_ok=gate_ok, reasons=reasons)


def judge_target(d, dist, sv):
    """目标轮判读（严格按审计 §4.4 矩阵；只用视频 LR 计数 / PD_CTX 绝对地址）。"""
    reasons = []
    blind = magic_ok(d)
    if blind:
        return dict(code="PROBE_BLIND", reasons=["magic 与 count 不一致：%s" % blind])
    vs = sv["video_lr"]
    if vs["g2_video"] + vs["fill_video"] == 0:
        return dict(code="VIDEO_PATH_UNCONFIRMED",
                    reasons=["视频 LR 计数=0（fill 0x89E930=%d / G2 0x89C43C=%d；"
                             "静照 fill=%d、其它 G2=%d 不得作为视频证据）"
                             % (vs["fill_video"], vs["g2_video"],
                                vs["fill_still"], vs["g2_other"])])
    mode = sv["mode"]
    if not (mode["sdm"] == EXPECT_SDM["target"] and mode["h"] == 1 and mode["v"] == 3):
        return dict(code="MODE_MISMATCH",
                    reasons=["目标模式不是 SDM10/h1/v3：SDM=%s h=%s v=%s"
                             "（h1v3 未真正应用 ⇒ 只修应用流程，不做 PDAF 补丁）"
                             % (mode["sdm"], mode["h"], mode["v"])])
    n_stat, n_gate, n_ce = (sv["counts"]["statpas"], sv["counts"]["gate_after"],
                            sv["counts"]["ce_write"])
    if n_stat == 0:
        return dict(code="STATPAS_ENTRY_ZERO",
                    reasons=["StatPas 视频入口=0（视频 LR 已确认）⇒ 查 Begin/End、stats type、"
                             "调用者；**不是**自动去改 P+0xE64"])
    rec = sv["record"]
    rec_enables_zero = all(x == 0 for x in rec["c98"]) and all(x == 0 for x in rec["ca4"])
    if n_gate == 0:
        if rec_enables_zero:
            return dict(code="STATPAS_EARLY_RETURN",
                        reasons=["StatPas 入口=%d 但门后=0，RECORD +0xC98/+0xCA4 全 0 ⇒ "
                                 "StatPas 早退（进入 E2 查 G2/记录构建，**不得**称 CE 已配置/B4）"
                                 % n_stat])
        return dict(code="STATPAS_GATE_BLOCKED",
                    reasons=["入口=%d、门后=0，但 RECORD 使能非全 0 ⇒ StatPas 中间门/描述符问题"
                             "（查 PAS desc、busy、strip、mode 分支）" % n_stat])
    if n_ce == 0:
        return dict(code="STATPAS_GATE_CE_BLOCKED",
                    reasons=["门后=%d 但 CE 写点(0xCF0570)=0 ⇒ StatPas 中间门/描述符问题；"
                             "**不得**据此判 B4（CE_WRITES 未发生）" % n_gate])
    pd = sv["pd"]
    if not (pd["pd_seq_advance"] or pd["aeac_left_sentinel"]):
        return dict(code="B4_CE_WRITES_NO_PD_DATA",
                    reasons=["CE 写点=%d>0，但 PD_CTX+8 不递增（样本 %s）且 AEAC 停在哨兵（%s）"
                             "⇒ B4：CE 数据面不产数（查 strip/area/address_lsi/DMA；不回 fill/T0）"
                             % (n_ce, pd["pd_seq_samples"], pd["aeac_samples"])])
    ring = sv.get("ring") or {}
    if ring.get("error"):
        return dict(code="INCONCLUSIVE_RING_UNREADABLE",
                    reasons=["PD_CTX+8 已递增（%s）但环不可读：%s ⇒ 不得判环无效/入环失败；"
                             "先修读取链再复测（审计 §3.8）"
                             % (pd["pd_seq_samples"], ring["error"])])
    if not ring.get("key_match"):
        return dict(code="PD_SEQ_ADVANCE_RING_INVALID",
                    reasons=["PD_CTX+8 已递增（%s）但 PD 环无 valid=1 且 key==PD_CTX+0x6C(%#x) 的槽"
                             " ⇒ 事件/回调/入环问题（查 0x37DC50→0x38A620→0x37DCD0）"
                             % (pd["pd_seq_samples"], pd["pd_key"])])
    if not pd["pdobj_c0_nonnull"]:
        return dict(code="RING_KEY_AF_LIFECYCLE",
                    reasons=["环有 key 匹配槽，但 pdobj+0xC0 仍 NULL ⇒ 环查找/key/生命周期问题"
                             "（查 0x37DE40 与记录复用）"])
    if sv["counts"]["af_pd_gate_nonzero"] == 0:
        return dict(code="AF_CONSUME_PRECONDITION",
                    reasons=["pdobj+0xC0 非 NULL，但 AF 站点 w20!=0 计数=0（PD 门未执行）⇒ "
                             "AF 消费前提问题（查半按/0x389ACC 前置；不再碰 CE）"])
    return dict(code="PD_CHAIN_ALIVE_REVIEW",
                reasons=["CE>0 且 PD_CTX+8 递增、AEAC 离开哨兵、环 key 匹配、pdobj+0xC0 非 NULL、"
                         "AF 门 w20!=0 ⇒ 数据链在本轮观测中活着；仍需真实 PD 行为/画质验证"])


# ================================================================ 对比（元数据校验）
def compare(ja, jb):
    """--compare：先校验元数据（probe hash/mode/patch/role），不一致拒比（硬断言 6）。"""
    for side, j in (("A", ja), ("B", jb)):
        for key in ("probe_hash", "mode", "patch_state", "role", "boot_nonce", "raw"):
            if key not in j:
                raise Err("拒比：%s 缺元数据 %s（旧版/手改 JSON？）" % (side, key))
    if ja["probe_hash"] != jb["probe_hash"]:
        raise Err("拒比：probe_hash 不一致（%s vs %s）⇒ 不是同一探针"
                  % (ja["probe_hash"][:16], jb["probe_hash"][:16]))
    if ja["probe_hash"] != PROBE_HASH:
        raise Err("拒比：JSON probe_hash 与本包不一致（探针包已换）")
    if ja["role"] != "control" or jb["role"] != "target":
        raise Err("拒比：A 必须是 --role control、B 必须是 --role target（当前 %s / %s）"
                  % (ja["role"], jb["role"]))
    if ja["patch_state"] != "stock":
        raise Err("拒比：正对照 patch_state 必须是 stock（当前 %r）" % ja["patch_state"])
    if jb["patch_state"] in ("stock", ""):
        raise Err("拒比：目标轮 patch_state 不能是 stock（当前 %r）" % jb["patch_state"])
    if ja["boot_nonce"] == jb["boot_nonce"]:
        raise Err("拒比：A/B 的 boot nonce 相同（%s）⇒ 两轮不是独立 stage/boot，"
                  "洞计数可能跨轮污染（审计 §2.6/§4.3）" % ja["boot_nonce"])
    if not isinstance(ja.get("mode"), dict) or not isinstance(jb.get("mode"), dict):
        raise Err("拒比：mode 元数据格式错误")
    ma, mb = ja["mode"], jb["mode"]
    if not (ma.get("sdm") == EXPECT_SDM["control"] and ma.get("h") == 1):
        raise Err("拒比：正对照模式必须是 SDM%d/h1（当前 SDM%s/h%s）⇒ 对照口径不成立"
                  % (EXPECT_SDM["control"], ma.get("sdm"), ma.get("h")))
    if not (mb.get("sdm") == EXPECT_SDM["target"] and mb.get("h") == 1
            and mb.get("v") == 3):
        raise Err("拒比：目标模式必须是 SDM%d/h1/v3（当前 SDM%s/h%s/v%s）⇒ h1v3 未真正应用"
                  % (EXPECT_SDM["target"], mb.get("sdm"), mb.get("h"), mb.get("v")))
    ca = ja.get("judge_control") or {}
    out = dict(name_a=ja.get("label"), name_b=jb.get("label"),
               probe_hash=ja["probe_hash"], boot_a=ja["boot_nonce"], boot_b=jb["boot_nonce"],
               patch_a=ja["patch_state"], patch_b=jb["patch_state"],
               mode_a=ja["mode"], mode_b=jb["mode"],
               verdict_a=ca.get("code"), verdict_b=(jb.get("judge_target") or {}).get("code"))
    if ca.get("code") != "CONTROL_ALIVE":
        out["code"] = "INCONCLUSIVE"
        out["conclusion"] = ("正对照未活（%s）⇒ 目标结果只能 INCONCLUSIVE，不得开启新路线"
                             "（审计 §4.4 行 1 / §5.3）" % ca.get("code"))
        out["stop_condition"] = "先修观测链/对照口径；目标轮作废"
        return out
    vt = jb.get("judge_target") or {}
    out["code"] = vt.get("code", "INCONCLUSIVE")
    out["conclusion"] = vt.get("reasons", [""])[0]
    out["stop_condition"] = ("①无 raw/无 live/无 boot id ⇒ 本轮不存在；"
                             "②同一判据连续两轮无新增信息 ⇒ 停止（§5.3）")
    return out


# ================================================================ 序列化 / 自测
def _jsonable(o):
    if isinstance(o, Counter) or isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(x) for x in o]
    return o


def _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4), *, h1slots=None, h6ring=None, h7ring=None):
    """构造合成洞（供 self-test）：counts=(H1..H7)。h1slots: list of dict overrides。"""
    raw = bytearray(END - BEGIN)

    def p32(off, v):
        struct.pack_into("<I", raw, off - BEGIN, v & 0xFFFFFFFF)

    def p64(off, v):
        struct.pack_into("<Q", raw, off - BEGIN, v & 0xFFFFFFFFFFFFFFFF)
    specs = [(H1D, "statpas_entry"), (H2D, "gate_after"), (H3D, "ce_write"),
             (H4D, "af_pd"), (H5D, "mode_ident"), (H6D, "fill_lr"), (H7D, "g2_lr")]
    for (spec, name), n in zip(specs, counts):
        p32(spec["magic"], (MAGIC[name] << 16) | n)
    defaults = dict(x0=0x1_17CDA6F8, lr=APP_VA + 0xDD0110, rec=0x1_17B74398,
                    c98=1, ca4=1, cb0=1, cbc=1, b64=1, pd_seq=0,
                    pd_key=0xABCD1234, pd_aeac=0xFFFF0000, event=0,
                    pdobj98=0, pdobj_c0=0, pdobj9c=0)
    for s in used_slots(counts[0]):
        b = H1D["slot0"] + H1D["slot_size"] * s
        f = dict(defaults)
        if h1slots:
            f.update(h1slots[s % len(h1slots)])
        p64(b, f["x0"]); p64(b + 8, f["lr"]); p64(b + 0x10, f["rec"])
        p32(b + 0x18, f["c98"]); p32(b + 0x1C, f["ca4"]); p32(b + 0x20, f["cb0"])
        p32(b + 0x24, f["cbc"]); p32(b + 0x28, f["b64"]); p32(b + 0x2C, f["pd_seq"])
        p32(b + 0x30, f["pd_key"]); p32(b + 0x34, f["pd_aeac"]); p32(b + 0x38, f["event"])
        p32(b + 0x3C, f["pdobj98"]); p64(b + 0x40, f["pdobj_c0"]); p32(b + 0x48, f["pdobj9c"])
    for s in used_slots(counts[1]):
        b = H2D["slot0"] + H2D["slot_size"] * s
        p64(b, 0x1_0FAB2970); p32(b + 8, 1); p32(b + 0xC, 0)
    for s in used_slots(counts[2]):
        b = H3D["slot0"] + H3D["slot_size"] * s
        p64(b, 0x0); p64(b + 8, 0x1_7F80020C); p32(b + 0x10, 1); p32(b + 0x14, 0)
    for s in used_slots(counts[3]):
        b = H4D["slot0"] + H4D["slot_size"] * s
        p32(b, 1); p32(b + 8, 0x100); p32(b + 0xC, 0xABCD1234)
        p32(b + 0x10, 0xFFFF0000); p32(b + 0x14, 0); p64(b + 0x18, 0); p32(b + 0x20, 0)
    for s in used_slots(counts[4]):
        b = H5D["slot0"] + H5D["slot_size"] * s
        p32(b, (APP_VA + 0x20C3F60) & 0xFFFFFFFF)   # w20 = SDM 指针低 32（现场物理现实）
        p64(b + 8, APP_VA + 0x20C3F60)              # SDM10 结构（指针表 slot10）
        p32(b + 0x10, 1); p32(b + 0x14, 3)
        p64(b + 0x18, 0x1_0F820000); p32(b + 0x20, 46); p32(b + 0x24, 46)  # [x22+4]/eSM
    for i in range(4):
        p64(H6D["ring"] + 8 * i, h6ring[i] if h6ring else APP_VA + LR_FILL_VIDEO)
        p64(H7D["ring"] + 8 * i, h7ring[i] if h7ring else APP_VA + LR_G2_VIDEO)
    return bytes(raw)


def _live_gates_true():
    return {k: True for k in ("cave", "statpas_entry", "gate_after", "ce_write",
                              "af_pd", "mode_ident", "fill_lr", "g2_lr")}


def _snapshot(label, role, patch_state, raw, gate=None, ring=None, aux=None):
    d = decode(raw)
    dist = distributions(d)
    bnonce = "00112233445566aa" if role == "control" else "8899aabbccddeeff"
    sv = status_vector(d, dist, raw, gate or _live_gates_true(), bnonce,
                       dict(role=role, patch_state=patch_state))
    sv["ring"] = ring or dict(key_match=False, slots=[], pd_key=sv["pd"]["pd_key"])
    if aux:
        sv["aux"] = aux
    if role == "control":
        jc, jt = judge_control(d, dist, sv), None
    else:
        jc, jt = None, judge_target(d, dist, sv)
    snap = dict(label=label, role=role, patch_state=patch_state, timestamp="self-test",
                boot_nonce=bnonce, probe_hash=PROBE_HASH,
                mode=dict(sv["mode"]), raw=raw.hex(), decode=_jsonable(d),
                distributions=_jsonable(dist), status_vector=_jsonable(sv),
                gate=gate or _live_gates_true(),
                judge_control=_jsonable(jc) if jc else None,
                judge_target=_jsonable(jt) if jt else None,
                aux=aux or {})
    return snap, d, dist, sv, jc or jt


def self_test():
    print("=== read_v71 self-test（离线；覆盖审计 §4.2C 语义验收）===")
    ok = fail = 0

    def ck(name, cond, detail=""):
        nonlocal ok, fail
        print(("  [PASS] " if cond else "  [FAIL] ") + name + (("  (" + detail + ")") if detail and not cond else ""))
        ok += 1 if cond else 0
        fail += 0 if cond else 1

    # 1) PD 绝对地址（硬断言 1）
    ck("1 pd_seq_addr == 0x4_15C0C1E8（PD_CTX+8）", PD_SEQ_PA == 0x4_15C0C1E8,
       hex(PD_SEQ_PA))
    ck("1b pd_seq_addr != STATS_CTX+8（0x4_17CDA700）",
       PD_SEQ_PA != STATS_CTX0_PLUS8_PA == 0x4_17CDA700)
    ck("1c pd_key/pd_data == 0x4_15C0C24C / 0x4_15C1708C",
       PD_KEY_PA == 0x4_15C0C24C and PD_AEAC_PA == 0x4_15C1708C)
    ck("1d 洞内 H1 采样的 PD 绝对字段确实是 PD_CTX 页（0x15C0C000/0x15C17000）",
       PD_SEQ_PA & ~0xFFF == 0x4_15C0C000 and PD_AEAC_PA & ~0xFFF == 0x4_15C17000)
    # 2) 无 CE hook 计数 ⇒ verdict 不得含 CE_WRITES/B4（硬断言 2）
    raw = _mk_raw(counts=(4, 3, 0, 4, 4, 4, 4))
    snap, d, dist, sv, jt = _snapshot("noce", "target", "h1v3+E1+E2", raw)
    ck("2 CE 计数=0 ⇒ verdict 不含 CE_WRITES/B4（得 %s）" % jt["code"],
       "CE_WRITES" not in jt["code"] and jt["code"] != "B4_CE_WRITES_NO_PD_DATA")
    ck("2b CE 计数=0 且门后>0 ⇒ STATPAS_GATE_CE_BLOCKED",
       jt["code"] == "STATPAS_GATE_CE_BLOCKED")
    # 3) 非视频 LR 不得使视频判据为真（硬断言 3）
    raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                  h6ring=[APP_VA + LR_FILL_STILL] * 4,
                  h7ring=[APP_VA + LR_G2_OTHER] * 4)
    snap, d, dist, sv, jt = _snapshot("stillonly", "target", "h1v3+E1+E2", raw)
    ck("3 静照/其它 LR 计数>0 且 StatPas>0 ⇒ 不得判视频（得 %s）"
       % jt["code"], jt["code"] == "VIDEO_PATH_UNCONFIRMED")
    ck("3b 视频 LR 分类只看 0x89E930/0x89C43C（fill_video=0/g2_video=0）",
       sv["video_lr"]["fill_video"] == 0 and sv["video_lr"]["g2_video"] == 0
       and sv["video_lr"]["fill_still"] == 4 and sv["video_lr"]["g2_other"] == 4)
    # 4) 入口>0 但 record 门=0 ⇒ STATPAS_EARLY_RETURN（硬断言 4）
    raw = _mk_raw(counts=(4, 0, 0, 4, 4, 4, 4),
                  h1slots=[dict(c98=0, ca4=0, cb0=0, cbc=0, b64=0)])
    snap, d, dist, sv, jt = _snapshot("early", "target", "h1v3+E1+E2", raw)
    ck("4 入口>0/门后=0/record 使能=0 ⇒ STATPAS_EARLY_RETURN（得 %s）"
       % jt["code"], jt["code"] == "STATPAS_EARLY_RETURN")
    # 5) 正对照未活 ⇒ INCONCLUSIVE（硬断言 5；模式必须先满足 SDM13/h1，否则是拒比而非 INCONCLUSIVE）
    ctrl_raw = bytearray(_mk_raw(counts=(4, 0, 0, 4, 4, 4, 4),
                                 h1slots=[dict(c98=0, ca4=0)]))
    for s in used_slots(4):
        b = H5D["slot0"] + H5D["slot_size"] * s
        struct.pack_into("<Q", ctrl_raw, b - BEGIN + 8, APP_VA + 0x20C41A0)  # SDM13
        struct.pack_into("<I", ctrl_raw, b - BEGIN + 0x10, 1)                  # h=1
    target_raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4))
    ca, _, _, _, _ = _snapshot("ctrl", "control", "stock", bytes(ctrl_raw))
    ta, _, _, _, _ = _snapshot("tgt", "target", "h1v3+E1+E2", target_raw)
    r = compare(ca, ta)
    ck("5 正对照未活 ⇒ INCONCLUSIVE（得 %s）" % r["code"], r["code"] == "INCONCLUSIVE")
    # 6) JSON 元数据（硬断言 6）
    for k in ("raw", "boot_nonce", "probe_hash", "mode", "patch_state"):
        ck("6 JSON 含 %s" % k, k in ca and ca[k] not in (None, ""))
    ck("6b raw 为完整洞 hex（长度 %d）" % (2 * (END - BEGIN)),
       ca["raw"] == ctrl_raw.hex())
    # 7) --out 真实可用（硬断言 7）
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.json"
        p.write_text(json.dumps(ca, ensure_ascii=False))
        back = json.loads(p.read_text())
        ck("7 --out 路径可写可读（json roundtrip）",
           back["probe_hash"] == PROBE_HASH and back["boot_nonce"] == ca["boot_nonce"])
    # 8) AEAC 只与明确哨兵比较（硬断言 8）
    raw = _mk_raw(counts=(4, 3, 2, 4, 4, 4, 4),
                  h1slots=[dict(pd_aeac=v) for v in (0xFFFF0000, 0xFFFFFFFF, 0xDEADBEEF, 0)])
    snap, d, dist, sv, jt = _snapshot("sent", "target", "h1v3+E1+E2", raw)
    ck("8 AEAC 全在哨兵集合内 ⇒ aeac_left_sentinel=False（不得当 PD 数据）",
       sv["pd"]["aeac_sentinel_only"] and not sv["pd"]["aeac_left_sentinel"])
    raw = _mk_raw(counts=(4, 3, 2, 4, 4, 4, 4),
                  h1slots=[dict(pd_aeac=0x11223344)])
    snap, d, dist, sv, jt = _snapshot("sent2", "target", "h1v3+E1+E2", raw)
    ck("8b AEAC=0x11223344（非哨兵）⇒ aeac_left_sentinel=True",
       sv["pd"]["aeac_left_sentinel"])
    # 9) PD 序号递增性（不得只用非零）
    # 写序 hit1..4 → slot 1,2,3,0；值 0x101..0x104
    raw = _mk_raw(counts=(4, 3, 2, 4, 4, 4, 4),
                  h1slots=[dict(pd_seq=v) for v in (0x104, 0x101, 0x102, 0x103)])
    snap, d, dist, sv, jt = _snapshot("adv", "target", "h1v3+E1+E2", raw)
    ck("9 PD 帧号 4 槽按写序递增 ⇒ pd_seq_advance=True", sv["pd"]["pd_seq_advance"])
    raw = _mk_raw(counts=(4, 3, 2, 4, 4, 4, 4),
                  h1slots=[dict(pd_seq=7)] * 4)
    snap, d, dist, sv, jt = _snapshot("const", "target", "h1v3+E1+E2", raw)
    ck("9b PD 帧号非零但恒定 ⇒ pd_seq_advance=False（不得当递增）",
       not sv["pd"]["pd_seq_advance"])
    # 10) B4 路径（CE>0 但 PD 不增/AEAC 停哨兵）
    raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                  h1slots=[dict(pd_seq=0, pd_aeac=0xFFFF0000)])
    snap, d, dist, sv, jt = _snapshot("b4", "target", "h1v3+E1+E2", raw)
    ck("10 CE>0 且 PD 不增/AEAC 停哨兵 ⇒ B4_CE_WRITES_NO_PD_DATA（得 %s）"
       % jt["code"], jt["code"] == "B4_CE_WRITES_NO_PD_DATA")
    # 11) 模式不符
    raw = bytearray(_mk_raw(counts=(4, 3, 4, 4, 4, 4, 4)))
    d = decode(bytes(raw))
    for s in used_slots(d["h5"]["count"]):
        b = H5D["slot0"] + H5D["slot_size"] * s
        struct.pack_into("<I", raw, b - BEGIN + 0x14, 2)   # v=2
    snap, d, dist, sv, jt = _snapshot("modebad", "target", "h1v3+E1+E2", bytes(raw))
    ck("11 SDM10/h1/v2（非 v3）⇒ MODE_MISMATCH（得 %s）" % jt["code"],
       jt["code"] == "MODE_MISMATCH")
    # 12) 对照存活
    ctrl_raw = bytearray(_mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                                 h1slots=[dict(pd_seq=0x100, pd_aeac=0x55667788)]))
    for s in used_slots(4):
        b = H5D["slot0"] + H5D["slot_size"] * s
        struct.pack_into("<Q", ctrl_raw, b - BEGIN + 8, APP_VA + 0x20C41A0)  # SDM13
        struct.pack_into("<I", ctrl_raw, b - BEGIN + 0x10, 1)                  # h=1
    ca2, _, _, _, jc = _snapshot("ctrl2", "control", "stock", bytes(ctrl_raw))
    ck("12 APS-C 1080p59.94（SDM13/h1）+ StatPas 入口/门后>0 ⇒ CONTROL_ALIVE",
       jc["code"] == "CONTROL_ALIVE", jc["code"])
    # 13) 对照靠 fill 也不能救（fill 不是存活条件）
    ctrl_raw = bytearray(_mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                                 h6ring=[0, 0, 0, 0],
                                 h1slots=[dict(pd_seq=0x100)]))
    for s in used_slots(4):
        b = H5D["slot0"] + H5D["slot_size"] * s
        struct.pack_into("<Q", ctrl_raw, b - BEGIN + 8, APP_VA + 0x20C41A0)
        struct.pack_into("<I", ctrl_raw, b - BEGIN + 0x10, 1)
    ca3, _, _, _, jc3 = _snapshot("ctrl3", "control", "stock", bytes(ctrl_raw))
    ck("13 对照不用 fill 命中作存活条件（fill=0 仍 CONTROL_ALIVE）",
       jc3["code"] == "CONTROL_ALIVE")
    # 14) compare 元数据拒比
    ca4, _, _, _, _ = _snapshot("ctrl4", "control", "stock", bytes(ctrl_raw))
    ta4, _, _, _, _ = _snapshot("tgt4", "target", "h1v3+E1+E2", target_raw)
    ta4_2 = dict(ta4)
    ta4_2["probe_hash"] = "deadbeef" * 8
    try:
        compare(ca4, ta4_2)
        refused = False
    except Err:
        refused = True
    ck("14 --compare 校验 probe_hash（不一致拒比）", refused)
    ta5 = dict(ta4); ta5["role"] = "control"
    try:
        compare(ca4, ta5)
        refused = False
    except Err:
        refused = True
    ck("14b --compare 校验 role（B 必须 target）", refused)
    ta6 = dict(ta4); ta6["patch_state"] = "stock"
    try:
        compare(ca4, ta6)
        refused = False
    except Err:
        refused = True
    ck("14c --compare 校验 patch_state（目标轮不得 stock）", refused)
    ma_bad = dict(ca4); ma_bad["mode"] = dict(ca4["mode"]); ma_bad["mode"]["sdm"] = 10
    try:
        compare(ma_bad, ta4)
        refused = False
    except Err:
        refused = True
    ck("14d --compare 校验正对照模式（必须 SDM13/h1）", refused)
    mb_bad = dict(ta4); mb_bad["mode"] = dict(ta4["mode"]); mb_bad["mode"]["v"] = 2
    try:
        compare(ca4, mb_bad)
        refused = False
    except Err:
        refused = True
    ck("14e --compare 校验目标模式（必须 SDM10/h1/v3）", refused)
    same_boot = dict(ta4); same_boot["boot_nonce"] = ca4["boot_nonce"]
    try:
        compare(ca4, same_boot)
        refused = False
    except Err:
        refused = True
    ck("14f --compare 校验 A/B boot nonce 不同（同 boot 拒比）", refused)
    # 15) 环 key 匹配判据（valid=1 且 key==PD_CTX+0x6C）
    ring = dict(key_match=True, pd_key=0xABCD1234,
                slots=[dict(slot=3, valid=1, key=0xABCD1234, match=True)])
    raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                  h1slots=[dict(pd_seq=v) for v in (0x104, 0x101, 0x102, 0x103)])
    snap, d, dist, sv, jt = _snapshot("ringbad", "target", "h1v3+E1+E2", raw,
                                      ring=dict(key_match=False, pd_key=0xABCD1234))
    ck("15 PD 递增但环无 key 匹配 ⇒ PD_SEQ_ADVANCE_RING_INVALID（得 %s）" % jt["code"],
       jt["code"] == "PD_SEQ_ADVANCE_RING_INVALID")
    raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                  h1slots=[dict(pd_seq=v) for v in (0x104, 0x101, 0x102, 0x103)])
    snap, d, dist, sv, jt = _snapshot("ringok", "target", "h1v3+E1+E2", raw, ring=ring)
    ck("15b 环匹配但 pdobj+0xC0=NULL ⇒ RING_KEY_AF_LIFECYCLE（得 %s）" % jt["code"],
       jt["code"] == "RING_KEY_AF_LIFECYCLE")
    # 16) 站点区间不共享 cache line（硬断言 9）
    regs = {k: tuple(int(x, 16) for x in v)
            for k, v in META["hole"]["per_hook_regions"].items()}
    keys = list(regs)
    disjoint = all((regs[a][1] <= regs[b][0] or regs[b][1] <= regs[a][0])
                   for i, a in enumerate(keys) for b in keys[i + 1:])
    lines = set()
    no_share = True
    for a in keys:
        lo, hi = regs[a]
        for ln in range(lo & ~0x3F, hi, 0x40):
            if ln in lines:
                no_share = False
            lines.add(ln)
    ck("16 洞区间两两不重叠且不共享任何 64B cache line", disjoint and no_share)
    rng = META["hole"]["read_range"]
    ck("16b 读窗覆盖全部 H1..H7 区间（%#x..%#x）" % (rng[0], rng[1]),
       rng[0] <= min(v[0] for v in regs.values())
       and rng[1] >= max(v[1] for v in regs.values()))
    # 17) 包级
    ck("17 desc=8 / NEW<=0x400 / FLAGS=1",
       META["stage"]["ndesc"] == 8 and META["stage"]["new_total"] <= 0x400
       and META["stage"]["flags"] == 1)
    ck("17b probe_hash 与 cave sha 稳定（build_v71.json 自洽）",
       META["probe_hash"] and META["caves"]["merged"]["sha256"]
       and hashlib.sha256(CAVE_PAYLOAD).hexdigest() == META["stage"]["cave_payload_sha256"])
    ck("17c boot nonce 位于 cave payload 尾部且不在洞区间",
       NONCE_OFF + NONCE_LEN == len(CAVE_PAYLOAD) and NONCE_OFF >= CAVE_CODE_LEN)
    ck("17d 每个 hook 原字与镜像一致（离线复核）",
       all(int(h["orig_word"], 16) == struct.unpack_from(
           "<I", _app_image(), int(h["file"], 16))[0] for h in META["hooks"].values()))
    # 18) 环不可读不得冒充"环无效"（审计 §3.8 的失败态区分）
    raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4),
                  h1slots=[dict(pd_seq=v) for v in (0x104, 0x101, 0x102, 0x103)])
    snap, d, dist, sv, jt = _snapshot(
        "ringerr", "target", "h1v3+E1+E2", raw,
        ring=dict(key_match=False, pd_key=0xABCD1234, slots=[],
                  error="PD 环读取失败（0x40fd61e18）"))
    ck("18 环不可读 ⇒ INCONCLUSIVE_RING_UNREADABLE（不得判环无效；得 %s）" % jt["code"],
       jt["code"] == "INCONCLUSIVE_RING_UNREADABLE")
    # 19) hole.slots 是唯一布局源（H2 曾出现 json 0x2220+idx*0x40 与 asm 0x2208+idx*0x10 不一致）
    sl = META["hole"].get("slots") or {}
    want = dict(statpas_entry=(0x2020, 0x50), gate_after=(0x2208, 0x10),
                ce_write=(0x2408, 0x18), af_pd=(0x2608, 0x28), mode_ident=(0x2808, 0x28))
    ok19 = all(k in sl and int(sl[k]["slot0"], 16) == v[0]
               and int(sl[k]["slot_size"], 16) == v[1] for k, v in want.items())
    ok19 = ok19 and int(sl["fill_lr"]["ring"], 16) == 0x2A08 and int(sl["g2_lr"]["ring"], 16) == 0x2C08
    ck("19 hole.slots 结构化布局 = asm 实际（H2 0x2208/0x10 等）", ok19)
    ok19b = all(int(sl[k]["slot0"], 16) + int(sl[k]["slot_size"], 16) * 4
                <= int(META["hole"]["per_hook_regions"][k][1], 16) for k in want)
    ck("19b 每站点 4 槽不越出本区间", ok19b)
    # 20) H2 count=3 时解码覆盖 slot3（跨 cache line 的字段由 spec 正确取）
    raw = _mk_raw(counts=(4, 3, 4, 4, 4, 4, 4))
    d = decode(raw)
    ck("20 H2 count=3 解码覆盖 slot1/2/3 且 strip/busy 正确",
       [x["slot"] for x in d["h2"]["slots"]] == [1, 2, 3]
       and all(x["strip"] == 1 and x["busy"] == 0 for x in d["h2"]["slots"]))
    # 21) dc 行数覆盖本区（H2 槽3 跨 0x2240 行的回归；build 侧同断言）
    ok21 = True
    for k, h in META["hooks"].items():
        lo, hi = META["hole"]["per_hook_regions"][k]
        lo, hi = int(lo, 16), int(hi, 16)
        need = ((hi - (lo & ~0x3F)) + 0x3F) // 0x40
        if h["audit"]["dc_civac"] < need:
            ok21 = False
    ck("21 每站点 dc civac 行数 ≥ 本区 64B 行数（H2 0x2200/0x2240）", ok21)
    print("\n=== self-test：PASS %d / FAIL %d ===" % (ok, fail))
    return 0 if fail == 0 else 1


# ================================================================ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["control", "target", "none"], default="none",
                    help="control=APS-C 1080p59.94 正对照；target=h1v3 60p 目标")
    ap.add_argument("--patch-state", default="", help="补丁状态元数据（stock / h1v3 / h1v3+E1+E2 …）")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="", help="JSON 落盘路径（必须支持；v7.0 缺）")
    ap.add_argument("--raw", action="store_true", help="打印洞 raw hex")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不连相机）")
    ap.add_argument("--compare", nargs=2, metavar=("CONTROL_JSON", "TARGET_JSON"),
                    help="对比两份 read json（A=正对照，B=目标；元数据不符拒比）")
    ap.add_argument("--no-live", action="store_true", help="跳过 cave/hook live 门禁回读")
    ap.add_argument("--expect-sdm", type=int, default=0, help="覆盖角色期望 SDM 号（调试）")
    a = ap.parse_args()
    if a.expect_sdm:
        EXPECT_SDM[a.role or "target"] = a.expect_sdm
    if a.self_test:
        return self_test()
    if a.compare:
        ja = json.loads(Path(a.compare[0]).read_text())
        jb = json.loads(Path(a.compare[1]).read_text())
        try:
            r = compare(ja, jb)
        except Err as e:
            print("!! %s" % e)
            return 2
        def _ms(m):
            if not isinstance(m, dict):
                return str(m)
            return "SDM%s/h%s/v%s/eSM%s" % (m.get("sdm"), m.get("h"), m.get("v"),
                                            m.get("esm"))
        print("=== v7.1 双轮对比（A=%s [%s] / B=%s [%s]）==="
              % (r["name_a"], _ms(r["mode_a"]), r["name_b"], _ms(r["mode_b"])))
        print("  probe_hash=%s  boot A/B=%s/%s  patch A/B=%s/%s"
              % (r["probe_hash"][:16], r["boot_a"], r["boot_b"], r["patch_a"], r["patch_b"]))
        print("  A(对照) verdict = %s\n  B(目标) verdict = %s" % (r["verdict_a"], r["verdict_b"]))
        print("\n=== 结论（code=%s）===\n  %s\n  停止条件：%s"
              % (r["code"], r["conclusion"], r["stop_condition"]))
        return 0

    import el3warm  # 延迟导入：--self-test/--compare 不碰 USB

    def rd(cam, pa, n, tag="", tries=6):
        start = pa & ~3
        end = (pa + n + 3) & ~3
        buf = bytearray()
        x = start
        while x < end:
            for _ in range(tries):
                try:
                    buf += cam.read48(x)
                    break
                except Exception:
                    time.sleep(0.8)
            else:
                raise SystemExit("read timeout %#x %s（读失败≠内容不一致）" % (x, tag))
            x += 4
        off = pa - start
        return bytes(buf[off:off + n])

    for req, flag in ((a.role == "none", "--role control|target"),
                      (not a.patch_state, "--patch-state")):
        if req:
            raise SystemExit("缺 %s：状态向量/元数据/compare 必需（审计 §5.1）" % flag)

    # 0x48 是读 DRAM 的唯一通道（0x5C 地址只有 32 位，见 240）；
    # cave 992B + 洞 3136B ≈ 1032 帧，单会话额度不够 ⇒ CamBox 每 150 帧按 fd 重开。
    from sess71 import CamBox
    cam = CamBox(limit=150, pace=0.01)
    try:
        print("=== live 门禁（v7.1：cave payload + 7 hook）===")
        gate = {}
        cave_live = rd(cam, CAVE_PA, len(CAVE_PAYLOAD), "cave")
        gate["cave"] = cave_live[:CAVE_CODE_LEN] == CAVE_CODE
        if not a.no_live:
            for name, h in META["hooks"].items():
                live = rd(cam, int(h["site_pa"], 16), 4, name)
                gate[name] = live.hex() in (h["orig_le"], h["new_le"])
                stock = live.hex() == h["orig_le"]
                print("  %-14s %#011x: %s %s"
                      % (name, int(h["site_pa"], 16), live.hex(),
                         "stock(未装)" if stock else
                         ("本包 b" if gate[name] else "!! 未知（未装/被覆盖）")))
            print("  cave payload %#011x: %s"
                  % (CAVE_PA, "OK(本包)" if gate["cave"] else "!! 非本包/未装"))
        else:
            gate.update({k: True for k in META["hooks"]})
            print("  --no-live：跳过 hook live 回读（结论要打折）")
        if not all(gate.values()):
            print("!! live 门禁 FAIL：%s" % [k for k, v in gate.items() if not v])

        boot_nonce = cave_live[NONCE_OFF:NONCE_OFF + NONCE_LEN].hex()
        raw = rd(cam, HOLE_PA + BEGIN, END - BEGIN, "hole")
        if a.raw:
            print("\nraw hole %#x + %#x..%#x:\n%s" % (HOLE_PA, BEGIN, END, raw.hex()))
        ring = dict(pd_key=0, key_match=False, slots=[], error="")
        pd_key = None
        ring_err = ""
        try:
            slots = []
            for i in range(PD_RING_SLOTS):
                pa = PD_RING_PA + i * PD_RING_STRIDE
                b = rd(cam, pa, 8, "ring%d" % i)
                valid = b[0]
                key = struct.unpack_from("<I", b, 4)[0]
                slots.append(dict(slot=i, valid=valid, key=key))
        except SystemExit:
            slots = []
            ring_err = "PD 环读取失败（0x%x）" % PD_RING_PA
            print("  !! %s ⇒ 环判据不可用（不得判 RING_INVALID）" % ring_err)
        aux = {}
        try:
            aux["last_sdm"] = struct.unpack("<I", rd(cam, LASTSDM_PA, 4, "lastsdm"))[0]
            g = rd(cam, GEOM_PUB_PA + 0x18, 16, "geom")
            aux["geom"] = dict(hact_x_h=struct.unpack_from("<I", g, 0)[0],
                               vact_x_v=struct.unpack_from("<I", g, 4)[0],
                               h=struct.unpack_from("<I", g, 8)[0],
                               v=struct.unpack_from("<I", g, 12)[0])
        except SystemExit:
            print("  !! 辅助模式指示读取失败（lastSDM/geom）")
        d = decode(raw)
        dist = distributions(d)
        sv = status_vector(d, dist, raw, gate, boot_nonce,
                           dict(role=a.role, patch_state=a.patch_state,
                                label=a.label, timestamp=time.strftime("%Y-%m-%dT%H:%M:%S")))
        pd_keys = [x["pd_key"] for x in d["h1"]["slots"]] + [x["pd_key"] for x in d["h4"]["slots"]]
        pd_key = Counter(pd_keys).most_common(1)[0][0] if pd_keys else 0
        slots2 = []
        for s in slots:
            match = (s["valid"] == 1 and s["key"] == pd_key)
            slots2.append(dict(s, match=match))
        ring = dict(pd_key=pd_key, key_match=any(s["match"] for s in slots2),
                    slots=slots2, error=ring_err)
        sv["ring"] = ring
        sv["aux"] = aux
        snap = dict(label=a.label, role=a.role, patch_state=a.patch_state,
                    timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
                    boot_nonce=boot_nonce, probe_hash=PROBE_HASH,
                    mode=dict(sv["mode"]), raw=raw.hex(),
                    decode=_jsonable(d), distributions=_jsonable(dist),
                    status_vector=_jsonable(sv), gate=gate)
        if a.role == "control":
            jc = judge_control(d, dist, sv)
            snap["judge_control"] = _jsonable(jc)
            snap["judge_target"] = None
            print("\n=== 判读（正对照；fill 命中不是存活条件） ===")
            print("  code=%s alive=%s" % (jc["code"], jc["alive"]))
            for r in jc["reasons"]:
                print("  · %s" % r)
        else:
            jt = judge_target(d, dist, sv)
            snap["judge_target"] = _jsonable(jt)
            snap["judge_control"] = None
            print("\n=== 判读（目标；只走审计 §4.4 矩阵） ===")
            print("  code=%s" % jt["code"])
            for r in jt["reasons"]:
                print("  · %s" % r)
        print("\n=== 状态向量 ===")
        print("  boot_id=%s probe_hash=%s" % (boot_nonce, PROBE_HASH[:16]))
        print("  mode=%s" % json.dumps(sv["mode"], ensure_ascii=False))
        print("  counts=%s" % json.dumps(sv["counts"], ensure_ascii=False))
        print("  video_lr=%s" % json.dumps(sv["video_lr"], ensure_ascii=False))
        print("  PD_CTX: seq=%s nondecreasing=%s advance=%s aeac=%s left_sentinel=%s "
              "pdobj_c0_nonnull=%s"
              % (sv["pd"]["pd_seq_samples"], sv["pd"]["pd_seq_nondecreasing"],
                 sv["pd"]["pd_seq_advance"], sv["pd"]["aeac_samples"],
                 sv["pd"]["aeac_left_sentinel"], sv["pd"]["pdobj_c0_nonnull"]))
        print("  ring: key_match=%s (pd_key=%#x)" % (ring["key_match"], pd_key))
        print("  aux=%s" % json.dumps(aux, ensure_ascii=False))
        out = Path(a.out) if a.out else (HERE / ("read_v71%s.json"
                                                 % ("_" + a.label if a.label else "")))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(snap, ensure_ascii=False, indent=1))
        print("\n  结果已存 %s" % out)
        print("  下一步：正对照与目标各一份后执行")
        print("    read_v71.py --compare <control.json> <target.json>")
        return 0
    finally:
        try:
            cam.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

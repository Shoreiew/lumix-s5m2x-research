#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_v54.py -- v5.4 录制中真相探针包判读：live 门禁 + 洞解码 + 自动判读

用法（仓库根执行；服务模式 2370，录制结束→电源周期后）：
  python work/s9port/probe/v54/read_v54.py
  python work/s9port/probe/v54/read_v54.py --label 60p --raw
  python work/s9port/probe/v54/read_v54.py --label 30p --diff work/s9port/probe/v54/read_v54_60p.json

判读字段（洞 PA 0x4_1A000000，读 0x100..0x260）：
  count/magic、8 组 {LR, plan, planC98, planCA4, plan+0x10, plan+0, eventA6658}；
  LR≈0x89C55C = 视频 capture_seq_monitor 路径；planC98=1 = 构建者已写 pas；
  eventA6658 bit1 = J1（PAS/PD 使能事件）。
注意：count 先 ++ 再 idx=count&7 ⇒ 第 k 次执行写组 k&7（首次写组 1，不是组 0）。
"""
import argparse
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "work" / "ctl"))
sys.path.insert(0, str(ROOT / "work" / "el3warm"))
import el3warm  # noqa: E402

HERE = Path(__file__).resolve().parent
META = json.loads((HERE / "build_v54.json").read_text())
CAVE = (HERE / "cave_v54.bin").read_bytes()
PAY = (ROOT / "work" / "mode7" / "m7_payload.bin").read_bytes()
EXP = (ROOT / "work" / "mode7" / "m7_expect.bin").read_bytes()

APP_PA = 0x4_1CA36000
APP_VA = 0x1_1CA36000
APP_SIZE = 36_160_000
CAVE_PA = int(META["cave"]["pa"], 16)
CAVE_VA = int(META["cave"]["va"], 16)
SDM_PA = int(META["sdm10"]["pa"], 16)
E1_PA = int(META["e1"]["pa"], 16)
HOOK_PA = int(META["hook"]["site_pa"], 16)
HOLE_PA = int(META["hole"]["pa"], 16)
E1_NOP = bytes.fromhex(META["e1"]["new_le"])
HOOK_NEW = bytes.fromhex(META["hook"]["new_le"])
HOOK_STOCK = bytes.fromhex(META["hook"]["orig_le"])

LR_VIDEO = 0x89C55C
LR_TOL = 0x40
LR_MAP = {int(k, 16): v for k, v in META["judgment"]["lr_path_map"].items()}


def rd(cam, pa, n, tag="", tries=6):
    start = pa & ~3
    end = (pa + n + 3) & ~3
    buf = bytearray()
    a = start
    while a < end:
        for _ in range(tries):
            try:
                buf += cam.read48(a)
                break
            except Exception:
                time.sleep(0.8)
        else:
            raise SystemExit("read timeout %#x %s（读失败≠内容不一致）" % (a, tag))
        a += 4
    off = pa - start
    return bytes(buf[off:off + n])


def fmt_ptr(v):
    if not v:
        return "0"
    if APP_VA <= v < APP_VA + APP_SIZE:
        return "0x%X (app file 0x%X)" % (v, v - APP_VA)
    return "0x%X" % v


def lr_name(lr):
    for a, nm in LR_MAP.items():
        if lr == a:
            return nm
    for a, nm in LR_MAP.items():
        if abs(lr - a) <= 0x10:
            return nm + "±"
    if abs(lr - LR_VIDEO) <= LR_TOL:
        return "视频路径±%#x" % (lr - LR_VIDEO)
    return "?"


def decode(hole):
    g4 = lambda off: struct.unpack_from("<I", hole, off - 0x100)[0]
    g8 = lambda off: struct.unpack_from("<Q", hole, off - 0x100)[0]
    e = dict(magic=g4(0x100), count=g4(0x104), raw=hole)
    e["groups"] = []
    for i in range(8):
        e["groups"].append(dict(
            i=i, lr=g8(0x140 + i * 8), plan=g8(0x180 + i * 8),
            c98=g4(0x1C0 + i * 4) & 0xFF, ca4=g4(0x1E0 + i * 4) & 0xFF,
            p10=g4(0x200 + i * 4) & 0xFF, p0=g4(0x220 + i * 4),
            ev=g4(0x240 + i * 4),
        ))
    return e


def judge(d):
    written = [g for g in d["groups"] if g["lr"] or g["plan"] or g["c98"] or g["ev"]]
    video = [g for g in written if abs(g["lr"] - LR_VIDEO) <= LR_TOL]
    c98on = [g for g in written if g["c98"] == 1]
    ca4on = [g for g in written if g["ca4"] == 1]
    evb = [g for g in written if g["ev"] & 2]
    evnz = [g for g in written if g["ev"] != 0]
    out = dict(verdict=None, label="", reasons=[], next_step="",
               written=len(written), video=len(video), c98on=len(c98on),
               ca4on=len(ca4on), ev_bit1=len(evb), ev_nonzero=len(evnz))
    if d["magic"] != 0xB8B8 or d["count"] == 0:
        out.update(verdict="NOT_TRIGGERED",
                   label="未触发：cave 一次都没执行（magic=%#x count=%d）"
                         % (d["magic"], d["count"]),
                   reasons=["hook 是否已装（看门禁）/ Begin thunk 0x8CB110 是否在录制中被调用 / "
                            "是否真的录了 60p"],
                   next_step="确认 hook live==b 编码、cave live==cave_v54.bin；再录 60p ≥30s；"
                             "若仍 count=0，查 0x8CB110 的 8 条提交路径是否被触发（录制模式/编码）")
        return out
    out["reasons"].append("count=%d，已写组=%d（8 组环形；组 i=最近一次 k≡i mod 8 的执行）"
                          % (d["count"], len(written)))
    for g in written:
        out["reasons"].append(
            "组%d: LR=%#x(%s) plan=%s C98=%d CA4=%d plan+0x10=%d plan+0=%#x event=%#x(bit1=%d)"
            % (g["i"], g["lr"], lr_name(g["lr"]), fmt_ptr(g["plan"]), g["c98"], g["ca4"],
               g["p10"], g["p0"], g["ev"], (g["ev"] >> 1) & 1))
    if video and c98on:
        out.update(verdict="VIDEO_PAS_ON",
                   label="★ 视频路径命中且 planC98=1：60p 构建者已写 pas[0]=1（门①②③通）",
                   next_step="看 eventA6658 bit1：=1 ⇒ 事件链④也通，卡点更下游（CE/PAS 描述符）；"
                             "=0 ⇒ 卡在门④（J1/PD 事件/跨组件 record+0x1C68）")
        if not evb:
            out["label"] += "；但事件 A6658 bit1=0 ⇒ 判④未通"
    elif video and not c98on:
        out.update(verdict="VIDEO_PAS_OFF",
                   label="视频路径命中，但 plan+0xC98 全为 0 ⇒ 构建者 pas 仍 0（门①②未通）",
                   reasons=out["reasons"] + [
                       "LR=0x89C55C 证明 60p 确实走 capture_seq_monitor（D4 已答）",
                       "planC98=0 的可能：SDM10 +0x8E 未生效（G2 sanitize 清 0）、E1 未执行、"
                       "plan 非构建者产物（0x89BE60 未写）"],
                   next_step="先看门禁：SDM10 live==h1v3 且 +0x8E=1？E1 live==NOP？"
                             "再看组内 plan+0x10（cmd 槽）：1=视频/2=?；若 plan+0x10 对但 C98=0 "
                             "⇒ E1/G2 未生效，考虑 E2（0x89BFF0 mov w2,#1）单变量")
    elif c98on:
        out.update(verdict="PAS_ON_NON_VIDEO",
                   label="planC98=1 但 LR 非视频路径 ±0x40 ⇒ pas 打开发生在非视频路径（口径问题）",
                   next_step="核对录制模式/编码是否走 8 条提交路径中的 still/AF 路径；"
                             "对照 LR 的路径名（见上）")
    elif written:
        out.update(verdict="NON_VIDEO_PATH",
                   label="hook 有命中（%d 组）但 LR 都不在视频路径 ±0x40 ⇒ 60p 没走 "
                         "capture_seq_monitor（触发面/模式问题）" % len(written),
                   next_step="看 LR 路径名：若全是 still_*/AF/raw ⇒ 录制触发没走到视频提交点；"
                             "确认录制确实是 60p（不是 30p/APS-C60p）")
    else:
        out.update(verdict="EMPTY_GROUPS",
                   label="count>0 但 8 组全 0（异常：magic 写了但采样失败？）",
                   next_step="检查 cave_v54.bin 是否为最新构建（196B）；洞是否被 staging 清洞覆盖")
    if evb:
        out["reasons"].append("事件 A6658 bit1=1 的组：%s"
                              % [g["i"] for g in evb])
    elif evnz:
        out["reasons"].append("事件 A6658 非 0 但 bit1=0 的组：%s（bit1=0 表示 J1 未置位）"
                              % [(g["i"], hex(g["ev"])) for g in evnz])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default=None)
    ap.add_argument("--diff", default=None)
    ap.add_argument("--raw", action="store_true")
    args = ap.parse_args()

    c = el3warm.Cam(cap48=4000)
    c.pace = 0.01
    snap = dict(label=args.label)
    try:
        # ---------------- live 门禁 ----------------
        print("=== live 门禁（v5.4：E1/hook/cave/SDM10/h1v3 四段）===")
        gate = {}
        e1 = rd(c, E1_PA, 4, "E1")
        gate["e1_nop"] = e1 == E1_NOP
        print("  E1   %#011x : %s  %s" % (E1_PA, e1.hex(),
                                          "OK(NOP)" if gate["e1_nop"] else "!! 非 NOP（E1 未应用/被回滚）"))
        hook = rd(c, HOOK_PA, 4, "hook")
        gate["hook"] = hook == HOOK_NEW
        print("  hook %#011x : %s  %s" % (HOOK_PA, hook.hex(),
                                          "OK(本包 b)" if gate["hook"] else
                                          ("stock（未装）" if hook == HOOK_STOCK else "!! 未知值")))
        cave = rd(c, CAVE_PA, len(CAVE), "cave")
        gate["cave"] = cave == CAVE
        print("  cave %#011x : %s  %s" % (CAVE_PA, cave[:16].hex(),
                                          "OK(cave_v54.bin)" if gate["cave"] else "!! 不匹配"))
        sdm = rd(c, SDM_PA, 192, "SDM10")
        n_diff = sum(1 for i in range(192) if sdm[i] != PAY[i])
        gate["sdm10"] = sdm == PAY[0:192]
        print("  SDM10 %#011x: 与 h1v3 差 %d 字节；+0x8E=%#x（h1v3=1）；%s"
              % (SDM_PA, n_diff, sdm[0x8E],
                 "OK(完整 h1v3)" if gate["sdm10"] else
                 ("stock" if sdm == EXP[0:192] else "!! 部分/未知")))
        four_ok = True
        for seg in META["h1v3_four"]:
            pa = int(seg["pa"], 16)
            ln = seg["len"]
            want = PAY[int(seg["payload_off"]):int(seg["payload_off"]) + ln]
            live = rd(c, pa, ln, seg["name"])
            ok = live == want
            four_ok &= ok
            print("  %-10s : %s %s" % (seg["name"], live.hex(), "OK(==payload)" if ok else "!! != payload"))
        gate["h1v3_four"] = four_ok
        gate["all"] = all(gate.values())
        print("  门禁 => %s" % ("ALL PASS" if gate["all"] else
                                "FAIL/部分（洞数据仍可读，但结论要打折）"))

        # ---------------- 洞解码 ----------------
        hole_raw = rd(c, HOLE_PA + 0x100, 0x160, "hole")
        if args.raw:
            print("\nraw hole 0x100..0x260:", hole_raw.hex())
        d = decode(hole_raw)
        print("\n=== 洞字段（PA %#x，读 0x100..0x260）===" % HOLE_PA)
        print("  magic=%#x  count=%d  %s"
              % (d["magic"], d["count"], "（v5.4 cave 已执行）" if d["magic"] == 0xB8B8 else "（未执行）"))
        print("  %-4s %-22s %-26s %-6s %-6s %-9s %-10s %s"
              % ("组", "LR(x30)", "plan(x1)", "C98", "CA4", "plan+0x10", "plan+0",
                 "eventA6658(bit1)"))
        for g in d["groups"]:
            if not (g["lr"] or g["plan"] or g["c98"] or g["ev"]):
                continue
            print("  %-4d %-22s %-26s %-6d %-6d %-9d %-10s %#x(bit1=%d)"
                  % (g["i"], "%#x %s" % (g["lr"], lr_name(g["lr"])), fmt_ptr(g["plan"]),
                     g["c98"], g["ca4"], g["p10"], hex(g["p0"]),
                     g["ev"], (g["ev"] >> 1) & 1))
        empty = [g["i"] for g in d["groups"]
                 if not (g["lr"] or g["plan"] or g["c98"] or g["ev"])]
        print("  空组：%s（count<8 时正常；k 次执行写组 k&7，首次写组 1）" % (empty,))

        # ---------------- 自动判读 ----------------
        j = judge(d)
        print("\n=== ★ 自动判读 ===")
        for r in j["reasons"]:
            print("  ·", r)
        print("  => 【%s】%s" % (j["verdict"], j["label"]))
        if j["next_step"]:
            print("     下一步：", j["next_step"])
        print("  路径/LR 映射：0x89C55C=capture_seq_monitor(视频)，0x8AC3F0=prores_raw，"
              "0x8ACC7C/0x8AD080=raw_dev，0x8AF190=AF，0x8B3F80/0x8B63A4/0x8B7010=still_*")
        snap["fields"] = dict(magic=d["magic"], count=d["count"], groups=d["groups"])
        snap["derived"] = dict(gate=gate, judge=j)
    finally:
        try:
            c.close()
        except Exception:
            pass

    # ---------------- 快照 / 对照 ----------------
    if args.label:
        out = HERE / ("read_v54_%s.json" % args.label)
        out.write_text(json.dumps(snap, indent=2, ensure_ascii=False))
        print("\n快照已存: %s" % out)
    if args.diff:
        prev = json.loads(Path(args.diff).read_text())
        pf = prev.get("fields", {})
        print("\n=== 与 %s 对照 ===" % args.diff)
        for k in ("magic", "count"):
            if pf.get(k) != snap["fields"][k]:
                print("  %s: %s -> %s" % (k, pf.get(k), snap["fields"][k]))
        pj = (prev.get("derived") or {}).get("judge") or {}
        j = snap["derived"]["judge"]
        if pj.get("verdict") != j["verdict"]:
            print("  判读: %s -> %s" % (pj.get("verdict"), j["verdict"]))
    print("\n判读完成。")
    return 0 if snap["derived"]["gate"]["all"] else 2


if __name__ == "__main__":
    sys.exit(main())

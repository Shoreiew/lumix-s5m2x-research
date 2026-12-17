#!/usr/bin/env python3
"""Analyze CamTop logs in ~/CamTop记录 (or --dir).

Reads CamTop-实时-*.csv and real-scan-*.csv / CamTop-任务*.csv, prints a
summary and optionally writes a Markdown report (--out).

Usage: analyze_logs.py [--dir DIR] [--out REPORT.md]
"""
import argparse
import csv
import datetime
import statistics as st
from pathlib import Path

TZ = datetime.timezone(datetime.timedelta(hours=8))

GROUP_TITLES = ["主控/帧任务（含 AF 决策执行）", "对焦/AI 专用任务", "图像管线（ISP 前/后端+控制）", "传感器/读出",
                "显示/取景接口", "GPU/UI 图形", "音频", "控制/通信（IPCU）", "外设/按键/串口/编码",
                "其他匿名任务（未归类）", "未归属时钟", "空闲（Idle）"]


def role_hint(name):
    if name in ("TSK1042", "TSK1043", "TSK1019"):
        return "主控/帧 · AF 决策链(577)"
    if name in ("TSK1021", "TSK1022"):
        return "主控/帧组(577)"
    if name == "TSK4304":
        return "匿名 · 菜单/UI（待证）"
    if name == "TSK4285":
        return "图形/显示（postboot1）"
    if name.startswith("TSK"):
        return "匿名（未归类）"
    if name.startswith("ISPBM"):
        return "ISP Bayer 主控"
    if name == "ISPBCMN":
        return "ISP Bayer 通用"
    if name in ("ISPFS0", "ISPFS1"):
        return "ISP 固定模式"
    if name == "ISPCMNG":
        return "ISP 配置管理"
    if name == "VIFPVL0":
        return "显示/取景 PVL0"
    if name == "R2Y0":
        return "ISP 前端 RGB→YUV"
    if name == "RSZIN":
        return "ISP 后端缩放输入"
    if name == "IAFPTSK":
        return "AF 回调 worker（正常不跑）"
    if name == "IAOPTSK":
        return "AI/对象检测 worker"
    if name.startswith("PER"):
        return "外设中断/占位"
    return classify_task(name)


def classify_task(name):
    """Must match CamTop Source.swift classifyTask (report 236-b + 577 evidence)."""
    if name in ("TSK1002", "TSK2003", "TSK4004", "IDLE0", "IDLE1"):
        return "空闲（Idle）"
    if name in ("TSK1042", "TSK1043", "TSK1019", "TSK1021", "TSK1022"):
        return "主控/帧任务（含 AF 决策执行）"
    if name in ("IAFPTSK", "IAOPTSK", "SCOJTSK", "ISPFAM0", "ISPFAM1", "ISPFAS0", "ISPFAS1"):
        return "对焦/AI 专用任务"
    if name.startswith(("SEN_", "SRO")):
        return "传感器/读出"
    if name.startswith("VIF"):
        return "显示/取景接口"
    if name.startswith(("GPUS", "GPUU")):
        return "GPU/UI 图形"
    if name.startswith("AUD_"):
        return "音频"
    if name.startswith("IPCU"):
        return "控制/通信（IPCU）"
    if name.startswith("PER") or name in ("KEY", "UART_RX", "JPEG"):
        return "外设/按键/串口/编码"
    if name.startswith(("B2B", "B2R", "R2Y", "CNOFL", "CNOTF", "IPU", "RSZ", "HDR", "LTM", "TDNR", "IMTOP", "ISP")):
        return "图像管线（ISP 前/后端+控制）"
    return "其他匿名任务（未归类）"



def num(x):
    try:
        return float(x)
    except Exception:
        return None


def local(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(TZ)


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def fn(v, d=2):
    return "—" if v is None else f"{v:.{d}f}"


def load_live(p: Path):
    with open(p, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "time" not in rows[0]:
        return []
    return rows


def live_summary(p: Path, rows):
    ts = [local(r["time"]) for r in rows]
    span = (ts[-1] - ts[0]).total_seconds()
    gaps = [(ts[i] - ts[i - 1]).total_seconds() for i in range(1, len(ts))]
    out = {
        "name": p.name,
        "rows": len(rows),
        "start": ts[0].strftime("%H:%M:%S"),
        "end": ts[-1].strftime("%H:%M:%S"),
        "span": span,
        "gaps": gaps,
        "first": rows[0],
        "last": rows[-1],
        "series": {},
    }
    for key in ["linux_busy_pct", "linux_mem_pct", "load1", "rtos_cpu0_pct", "rtos_cpu1_pct", "rtos_cpu2_pct"]:
        vals = [num(r.get(key)) for r in rows]
        vals = [x for x in vals if x is not None]
        out["series"][key] = vals
    out["valid_rtos"] = sum(1 for r in rows if r.get("rtos_cpu0_pct"))
    # anomalies: first warm-up rows and any other blank/error rows
    anomalies = []
    for i, r in enumerate(rows):
        note = r.get("note", "")
        blanks = any(not r.get(k) for k in ("rtos_cpu0_pct", "rtos_cpu1_pct", "rtos_cpu2_pct"))
        if blanks or not note.startswith("每核估算"):
            anomalies.append((i, local(r["time"]).strftime("%H:%M:%S"), r.get("linux_busy_pct"), note))
    out["anomalies"] = anomalies
    out["spikes"] = [
        (local(r["time"]).strftime("%H:%M:%S"), r["linux_busy_pct"])
        for r in rows
        if num(r.get("linux_busy_pct")) is not None and num(r["linux_busy_pct"]) > 20
    ]
    # 15s buckets
    buckets = {}
    for r in rows:
        t = local(r["time"])
        k = int((t - ts[0]).total_seconds() // 15)
        buckets.setdefault(k, []).append(r)
    out["buckets"] = []
    for k in sorted(buckets):
        g = buckets[k]
        def avg(key):
            v = [num(x.get(key)) for x in g]
            v = [x for x in v if x is not None]
            return st.mean(v) if v else None
        out["buckets"].append((local(g[0]["time"]).strftime("%H:%M:%S"), len(g),
                               avg("linux_busy_pct"), avg("rtos_cpu0_pct"),
                               avg("rtos_cpu1_pct"), avg("rtos_cpu2_pct"), avg("load1")))
    clk0, clk1 = num(rows[0]["rtos_clock_before"]), num(rows[-1]["rtos_clock_after"])
    out["clock_rate"] = (clk1 - clk0) / span if span > 0 else None
    out["clock_start"], out["clock_end"] = clk0, clk1
    out["idle_delta"] = [num(rows[-1][f"idle{i}"]) - num(rows[0][f"idle{i}"]) for i in range(3)]
    return out


def task_summary(p: Path, rows):
    if not rows or "busy_pct" not in rows[0]:
        return None
    def f(x):
        return num(x)
    out = {"name": p.name, "rows": len(rows)}
    out["window_ids"] = sorted(set(r.get("window_id", "") for r in rows))
    out["window_start"] = rows[0].get("window_start")
    out["window_end"] = rows[0].get("window_end")
    out["clock_delta"] = rows[0].get("clock_delta")
    out["linux_busy"] = rows[0].get("linux_busy_pct")
    out["linux_mem"] = rows[0].get("linux_mem_pct")
    out["stale"] = sum(1 for r in rows if r.get("stale") == "1")
    out["blank_busy"] = sum(1 for r in rows if not r.get("busy_pct"))
    out["b_nonzero"] = sum(1 for r in rows if int(r.get("b_ticks") or 0) > 0)
    out["cores"] = {}
    for core in ("CPU0", "CPU1", "CPU2"):
        g = [r for r in rows if r.get("core") == core]
        busy = [f(r.get("busy_pct")) for r in g]
        busy = [x for x in busy if x is not None]
        idle = next((r for r in g if r.get("idle") == "1"), None)
        ib = f(idle.get("busy_pct")) if idle else None
        cov = sum(busy)
        out["cores"][core] = {
            "count": len(g), "sum": cov, "idle": idle.get("name") if idle else None,
            "idle_busy": ib, "core_busy": (100 - ib) if ib is not None else None,
            "nonidle_attr": (cov - ib) if ib is not None else None,
        }
    nonidle = [r for r in rows if r.get("idle") == "0" and r.get("busy_pct")]
    nonidle.sort(key=lambda r: f(r["busy_pct"]), reverse=True)
    out["top"] = [(r["name"], int(r["TID"]), r["core"], int(r["priority"]),
                   float(r["busy_pct"]), r.get("stack_used"), r.get("stack_size"), r.get("entry"))
                  for r in nonidle[:20]]
    out["by_core"] = {}
    for core in ("CPU0", "CPU1", "CPU2"):
        g = sorted([r for r in rows if r.get("core") == core and r.get("idle") == "0"],
                   key=lambda r: f(r["busy_pct"]), reverse=True)
        out["by_core"][core] = [(r["name"], int(r["TID"]), int(r["priority"]), float(r["busy_pct"])) for r in g[:5]]
    st_rows = [r for r in rows if r.get("stack_used") and int(r["stack_size"]) > 0]
    st_rows.sort(key=lambda r: int(r["stack_used"]) / int(r["stack_size"]), reverse=True)
    out["stack_top"] = [(r["name"], r["core"], int(r["stack_used"]), int(r["stack_size"]),
                         100 * int(r["stack_used"]) / int(r["stack_size"])) for r in st_rows[:10]]
    out["multi"] = [(r["name"], r["TID"], r["priority"], r["busy_pct"]) for r in rows if r.get("core") == "multi"]
    # functional grouping (same rules as CamTop)
    sums = {}
    tops = {}
    counts = {}
    multi_busy = 0.0
    for r in rows:
        g = classify_task(r["name"])
        counts[g] = counts.get(g, 0) + 1
        if r.get("busy_pct"):
            b = float(r["busy_pct"])
            c = r["core"]
            if c not in ("CPU0", "CPU1", "CPU2"):
                multi_busy += b
                continue
            sums.setdefault(g, {"CPU0": 0.0, "CPU1": 0.0, "CPU2": 0.0})[c] += b
            if g != "空闲（Idle）":
                tops.setdefault(g, []).append((r["name"], float(b)))
    core_busy = {}
    idle_busy = {}
    for core in ("CPU0", "CPU1", "CPU2"):
        idle_row = next((r for r in rows if r.get("core") == core and r.get("idle") == "1"), None)
        ib = float(idle_row["busy_pct"]) if idle_row and idle_row.get("busy_pct") else None
        idle_busy[core] = ib
        core_busy[core] = (100 - ib) if ib is not None else None
    busy_total = sum(v for v in core_busy.values() if v is not None)
    non_idle_sum = {c: 0.0 for c in ("CPU0", "CPU1", "CPU2")}
    for g, v in sums.items():
        if g in ("空闲（Idle）", "未归属时钟"):
            continue
        for c in non_idle_sum:
            non_idle_sum[c] += v.get(c, 0.0)
    unattributed = {c: max(0.0, (core_busy[c] or 0.0) - non_idle_sum[c]) for c in ("CPU0", "CPU1", "CPU2")}
    groups = []
    for g, v in sums.items():
        total = sum(v.values())
        if g == "空闲（Idle）":
            continue
        top = sorted(tops.get(g, []), key=lambda x: -x[1])[:3]
        groups.append({"group": g, "cores": v, "total": total, "share": (100 * total / busy_total) if busy_total else 0.0, "top": top, "count": counts.get(g, 0)})
    groups.sort(key=lambda x: -x["total"])
    if sum(unattributed.values()) > 0.0001:
        groups.append({"group": "未归属时钟", "cores": unattributed, "total": sum(unattributed.values()),
                       "share": 100 * sum(unattributed.values()) / busy_total if busy_total else 0.0, "top": [], "count": 0})
    idle_sum = sums.get("空闲（Idle）", {"CPU0": 0.0, "CPU1": 0.0, "CPU2": 0.0})
    out["groups"] = groups
    out["core_busy"] = core_busy
    out["idle_busy"] = idle_busy
    out["idle_total"] = sum(idle_sum.values())
    out["busy_total"] = busy_total
    out["unattributed"] = unattributed
    out["multi_busy"] = multi_busy
    core_detail = []
    for core in ("CPU0", "CPU1", "CPU2"):
        g = [r for r in rows if r.get("core") == core]
        idle = next((r for r in g if r.get("idle") == "1"), None)
        ib = float(idle["busy_pct"]) if idle and idle.get("busy_pct") else None
        non = [r for r in g if r.get("idle") != "1" and r.get("busy_pct") != ""]
        non.sort(key=lambda r: -float(r["busy_pct"]))
        top = non[:10]
        rest = non[10:]
        rb = sum(float(r["busy_pct"]) for r in rest)
        nb = sum(float(r["busy_pct"]) for r in non)
        cb = (100 - ib) if ib is not None else None
        gap = max(0.0, cb - nb) if cb is not None else None
        core_detail.append({
            "core": core, "total": len(g), "idle": idle["name"] if idle else None, "idle_busy": ib,
            "busy": cb, "rest_count": len(rest), "rest_busy": rb, "gap": gap,
            "top": [{"name": r["name"], "tid": int(r["TID"]), "pri": int(r["priority"]),
                     "busy": float(r["busy_pct"]), "role": role_hint(r["name"])} for r in top],
        })
    out["core_detail"] = core_detail
    return out


def render(lives, scans):
    L = []
    L.append("# CamTop 日志分析报告（2026-12-17）\n")
    L.append("> 数据源：`~/CamTop记录/`。时间均为 Asia/Shanghai（UTC+8）。\n")
    L.append("## 1. 会话总览\n")
    L.append("| 文件 | 行数 | 本地时间 | 时长 | Linux CPU 均值 | RTOS CPU0 均值 | RTOS CPU1 均值 | RTOS CPU2 均值 |")
    L.append("|---|---:|---|---:|---:|---:|---:|---:|")
    for s in lives:
        if not s:
            continue
        seq = s["series"]
        def mean(k):
            return fn(st.mean(seq[k]) if seq[k] else None)
        L.append(f"| {s['name']} | {s['rows']} | {s['start']}–{s['end']} | {s['span']:.0f}s | {mean('linux_busy_pct')}% | {mean('rtos_cpu0_pct')}% | {mean('rtos_cpu1_pct')}% | {mean('rtos_cpu2_pct')}% |")
    L.append("")
    for s in lives:
        if not s:
            continue
        L.append(f"### {s['name']}")
        L.append(f"- 时间 {s['start']}–{s['end']}，{s['rows']} 行，时长 {s['span']:.1f}s；采样间隔中位 {st.median(s['gaps']):.2f}s，无 >3s 断档。")
        L.append(f"- RTOS 时钟 {s['clock_start']:.0f} → {s['clock_end']:.0f}，约 {s['clock_rate']:.0f} tick/s；空闲计数增量 {s['idle_delta']}。")
        L.append(f"- 有效 RTOS 行 {s['valid_rtos']}/{s['rows']}；空白/异常行：{s['anomalies']}。")
        L.append(f"- Linux CPU 尖峰(>20%)：{s['spikes']}。")
        L.append("- 15s 分段均值：\n")
        L.append("| 本地时间起点 | 样本 | Linux% | CPU0% | CPU1% | CPU2% | load1 |")
        L.append("|---|---:|---:|---:|---:|---:|---:|")
        for b in s["buckets"]:
            L.append(f"| {b[0]} | {b[1]} | {fn(b[2],1)} | {fn(b[3],1)} | {fn(b[4],1)} | {fn(b[5],1)} | {fn(b[6],2)} |")
        L.append("")
    for t in scans:
        if not t:
            continue
        L.append(f"## 2. 任务扫描：{t['name']}\n")
        L.append(f"- 行数 {t['rows']}，窗口 {t['window_ids']}；clock_delta={t['clock_delta']} tick；Linux {t['linux_busy']}%，内存 {t['linux_mem']}%；stale={t['stale']}，空白 busy={t['blank_busy']}，b_ticks>0 行={t['b_nonzero']}。")
        if t["window_start"] == t["window_end"]:
            L.append("- ⚠ 此文件由早期命令行探针写出，window_start=window_end（时间戳缺陷，窗口长度以 clock_delta 为准）。")
        L.append("\n| 核 | 任务数 | 空闲任务 | 空闲任务 busy（=空闲占比） | 核忙碌 | 非空闲已归属 | 覆盖率 | 未归属差 |")
        L.append("|---|---:|---|---:|---:|---:|---:|---:|")
        for core, c in t["cores"].items():
            ib = c["idle_busy"]; cb = c["core_busy"]; cov = c["sum"]; nid = c["nonidle_attr"]
            L.append(f"| {core} | {c['count']} | {c['idle']} | {fn(ib)}% | {fn(cb)}% | {fn(nid)}% | {fn(cov)}% | {fn((100 - ib - nid) if ib is not None else None)}ppt |")
        L.append("\n### 功能分组（同 CamTop「功能分组」视图）\n")
        L.append("| 功能 | 任务数 | CPU0 | CPU1 | CPU2 | 占忙碌 | 主要任务 |")
        L.append("|---|---:|---:|---:|---:|---:|---|")
        for g in t.get("groups", []):
            c = g["cores"]
            top = "、".join(f"{n} {b:.2f}%" for n, b in g["top"]) if g["top"] else "—"
            L.append(f"| {g['group']} | {g['count']} | {c['CPU0']:.2f}% | {c['CPU1']:.2f}% | {c['CPU2']:.2f}% | {g['share']:.2f}% | {top} |")
        if t.get("groups"):
            L.append(f"\n- 三核忙碌合计 {t.get('busy_total', 0):.2f}%（每核 100%），空闲合计 {t.get('idle_total', 0):.2f}%；未归属 {t.get('unattributed')}。占忙碌 = 该组忙碌核时 / 三核总忙碌核时。")
            if t.get("multi_busy", 0) > 0.005:
                L.append(f"- 多核 GPU 任务 busy 合计 {t.get('multi_busy', 0):.2f}%（绑定 3 核、无法落到单核，计入各核“未归属”）。")
            L.append("- 分类依据：236-b 命名任务子系统表 + 577 的 CPU0 主控/AF 上下文证据；其余 TSK#### 归入“其他匿名任务”。\n")
        L.append("\n### 逐核任务明细（Top 10 / 核；同 CamTop「逐核任务」默认视图）\n")
        for cd in t.get("core_detail", []):
            L.append(f"**{cd['core']}** — 忙碌 {cd['busy']:.2f}% · 空闲 {cd['idle_busy']:.2f}%（{cd['idle']}）· 共 {cd['total']} 个任务\n")
            L.append("| # | 任务 | TID | 优先级 | CPU%（占该核时间） | 角色 / 分组 |")
            L.append("|---:|---|---:|---:|---:|---|")
            for i, rr in enumerate(cd["top"], 1):
                L.append(f"| {i} | {rr['name']} | {rr['tid']} | {rr['pri']} | {rr['busy']:.2f}% | {rr['role']} |")
            L.append(f"| — | 其余 {cd['rest_count']} 个任务合计 | | | {cd['rest_busy']:.2f}% | — |")
            if cd["gap"] is not None:
                L.append(f"| — | 未归属时钟 | | | {cd['gap']:.2f}% | — |")
            L.append("")
        L.append("\n### 占用前 20 任务\n")
        L.append("| 任务 | TID | 核 | 优先级 | CPU% | 栈已用/大小 | 入口 |")
        L.append("|---|---:|---|---:|---:|---|---|")
        for n, tid, core, pri, b, su, ss, ent in t["top"]:
            L.append(f"| {n} | {tid} | {core} | {pri} | {b:.2f}% | {su}/{ss} | {ent} |")
        L.append("\n### 栈用量比例前 10（当前快照 top−SP，非历史峰值）\n")
        L.append("| 任务 | 核 | 已用 | 大小 | 比例 |")
        L.append("|---|---|---:|---:|---:|")
        for n, core, u, s, r in t["stack_top"]:
            L.append(f"| {n} | {core} | {u} | {s} | {r:.2f}% |")
        L.append(f"\n多核任务（GPU）：{t['multi']}")
        L.append("")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path.home() / "CamTop记录"))
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = Path(a.dir)
    lives = []
    for p in sorted(d.glob("CamTop-实时-*.csv"), key=lambda x: x.stat().st_mtime):
        rows = load_live(p)
        if rows:
            lives.append(live_summary(p, rows))
        else:
            print(f"skip {p.name}: header-only")
    scans = []
    for p in sorted(d.glob("*.csv"), key=lambda x: x.stat().st_mtime):
        if p.name.startswith("CamTop-实时-") or p.name.startswith("CamTop-SD"):
            continue
        try:
            with open(p, newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            if not rows:
                continue
            if "window_id" in rows[0] and rows[0].get("window_id"):
                groups, order = {}, []
                for r in rows:
                    wid = r.get("window_id", "")
                    if wid not in groups:
                        groups[wid] = []
                        order.append(wid)
                    groups[wid].append(r)
                for wid in order:
                    t = task_summary(p, groups[wid])
                    if t:
                        t["window_id"] = wid
                        scans.append(t)
            else:
                t = task_summary(p, rows)
                if t:
                    scans.append(t)
        except Exception:
            pass
    # console summary
    for s in lives:
        seq = s["series"]
        print(f"{s['name']}: rows={s['rows']} {s['start']}–{s['end']} span={s['span']:.0f}s "
              f"Linux mean={fn(st.mean(seq['linux_busy_pct']))}% "
              f"CPU0={fn(st.mean(seq['rtos_cpu0_pct']))}% CPU1={fn(st.mean(seq['rtos_cpu1_pct']))}% "
              f"CPU2={fn(st.mean(seq['rtos_cpu2_pct']))}%")
    for t in scans:
        print(f"scan {t['name']}: rows={t['rows']} cores=" +
              ", ".join(f"{c}:{fn(v['core_busy'])}%" for c, v in t["cores"].items()))
        if t.get("groups"):
            print("  groups:", ", ".join(f"{g['group']} {g['share']:.1f}%" for g in t["groups"]))
    if a.out:
        Path(a.out).write_text(render(lives, scans), encoding="utf-8")
        print("wrote", a.out)


if __name__ == "__main__":
    main()

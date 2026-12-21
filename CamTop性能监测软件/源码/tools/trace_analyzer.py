#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trace_analyzer.py -- offline analysis of a high-rate run-slot trace.

Input: text produced by `readmem trace <ms> [hz]` (or a synthetic trace):
    TR <t_ms> <core> <task-name>
    TRACE samples=<n> elapsed_ms=<ms> hz=<hz> step_ms=<ms> switches=<n>
where each TR line is emitted when a core's active/current task changes.

What it measures (only what a run-slot trace can support):
  - per-task run intervals, total/mean/median/p95/max run, number of runs,
    start-to-start spacing (period median/CV/max gap), longest gap;
  - per-core non-idle (busy) share and context switches;
  - optional --budget task=ms : runs whose *execution duration* > budget;
  - optional --period task=ms : run > period (overrun), start spacing > 1.5x
    period (late/period slip) -- still NOT a full deadline-miss calculation;
  - optional --edge A>B : gap from each A run end to the next B start
    (candidate handoff; trace alone does not prove the dependency).
IMPORTANT: run-slot trace has no release time / ready-queue state. It cannot
tell a deadline miss (response R=f-r) or who blocked whom by itself. Use it
together with producer->consumer edges, true TCB state/wake trace, or frame
counters. `q2` is NOT a ready state.
"""
import argparse
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

IDLE = {"TSK1002", "TSK2003", "TSK4004", "IDLE0", "IDLE1"}


def parse_trace(path):
    events = []          # (t_ms, seq, core, name)
    markers = []         # (t_ms, label)
    meta = {}
    for ln, raw in enumerate(Path(path).read_text(errors="replace").splitlines(), 1):
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        parts = t.split()
        if parts[0] == "TR" and len(parts) >= 4:
            try:
                events.append((float(parts[1]), len(events), int(parts[2]), " ".join(parts[3:])))
            except ValueError:
                continue
        elif parts[0] == "MARK" and len(parts) >= 3:
            try:
                markers.append((float(parts[1]), " ".join(parts[2:])))
            except ValueError:
                pass
        elif parts[0] == "TRACE":
            for tok in parts[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    try:
                        meta[k] = float(v) if "." in v else int(v)
                    except ValueError:
                        meta[k] = v
    events.sort(key=lambda e: (e[0], e[1]))
    markers.sort(key=lambda x: x[0])
    return events, markers, meta


def build_intervals(events, elapsed):
    """Reconstruct [start,end) run intervals per core from change events."""
    cur = {}            # core -> (start, name)
    intervals = []      # dict task, core, start, end, dur
    for t, _, core, name in events:
        if core in cur:
            st, old = cur[core]
            if t > st:
                intervals.append(dict(task=old, core=core, start=st, end=t, dur=t - st))
        cur[core] = (t, name)
    for core, (st, name) in cur.items():
        if elapsed > st:
            intervals.append(dict(task=name, core=core, start=st, end=elapsed, dur=elapsed - st))
    intervals.sort(key=lambda x: (x["start"], x["core"]))
    return intervals


def pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[i]


def summarize_task(ivs, elapsed):
    starts = [x["start"] for x in ivs]
    durs = [x["dur"] for x in ivs]
    s2s = [starts[i + 1] - starts[i] for i in range(len(starts) - 1)]
    gaps = [max(0.0, ivs[i]["start"] - ivs[i - 1]["end"]) for i in range(1, len(ivs))]
    mean_s2s = statistics.mean(s2s) if s2s else 0.0
    sd_s2s = statistics.pstdev(s2s) if len(s2s) > 1 else 0.0
    return dict(
        runs=len(ivs), cores=sorted({x["core"] for x in ivs}),
        total_ms=round(sum(durs), 2), share_pct=round(100 * sum(durs) / elapsed, 2) if elapsed else 0,
        mean_run_ms=round(statistics.mean(durs), 2) if durs else 0,
        median_run_ms=round(statistics.median(durs), 2) if durs else 0,
        p95_run_ms=round(pct(durs, .95), 2), max_run_ms=round(max(durs), 2) if durs else 0,
        min_start_ms=round(min(starts), 2) if starts else None,
        max_start_ms=round(max(starts), 2) if starts else None,
        mean_start_to_start_ms=round(mean_s2s, 2), median_start_to_start_ms=round(statistics.median(s2s), 2) if s2s else 0,
        p95_start_to_start_ms=round(pct(s2s, .95), 2), max_start_to_start_ms=round(max(s2s), 2) if s2s else 0,
        start_to_start_cv=round(sd_s2s / mean_s2s, 3) if mean_s2s else 0,
        max_gap_ms=round(max(gaps), 2) if gaps else 0,
        _durs=durs, _s2s=s2s,
    )


def apply_limits(task, st, periods, budgets):
    out = {}
    p = periods.get(task)
    if p:
        over = [d for d in st["_durs"] if d > p]
        slips = [x for x in st["_s2s"] if x > 1.5 * p]
        out["period_ms"] = p
        out["overrun_runs_gt_period"] = len(over)
        out["max_overrun_ms"] = round(max([d - p for d in over], default=0.0), 2)
        out["start_slips_gt_1_5x_period"] = len(slips)
        out["max_start_slip_ms"] = round(max([x - p for x in slips], default=0.0), 2)
    b = budgets.get(task)
    if b:
        over = [d for d in st["_durs"] if d > b]
        out["budget_ms"] = b
        out["over_budget_runs"] = len(over)
        out["max_over_budget_ms"] = round(max([d - b for d in over], default=0.0), 2)
    return out


def edge_stats(intervals, a, b, window_ms):
    by = defaultdict(list)
    for iv in intervals:
        by[iv["task"]].append(iv)
    for v in by.values():
        v.sort(key=lambda x: x["start"])
    bs = by.get(b, [])
    gaps = []
    missed = 0
    for av in by.get(a, []):
        # first B start at/after A end (could be on any core)
        nxt = next((x for x in bs if x["start"] >= av["end"] - 1e-9), None)
        if nxt is None or (window_ms and nxt["start"] - av["end"] > window_ms):
            missed += 1
            continue
        gaps.append(nxt["start"] - av["end"])
    return dict(edge=f"{a}>{b}", a_runs=len(by.get(a, [])), b_runs=len(bs), matched=len(gaps),
                unmatched_a_runs=missed, window_ms=window_ms,
                gap_min_ms=round(min(gaps), 2) if gaps else None,
                gap_median_ms=round(statistics.median(gaps), 2) if gaps else None,
                gap_p95_ms=round(pct(gaps, .95), 2) if gaps else None,
                gap_max_ms=round(max(gaps), 2) if gaps else None)


def load_markers(path):
    """Read `t_ms label` lines (or `label,t_ms` CSV-ish? no: t first)."""
    out = []
    for raw in Path(path).read_text(errors="replace").splitlines():
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        parts = t.replace(",", " ").split(None, 1)
        if len(parts) < 2:
            continue
        try:
            out.append((float(parts[0]), parts[1].strip()))
        except ValueError:
            pass
    return out


def build_segments(intervals, markers, elapsed, topn=5):
    """Marker-delimited segments: per-core busy%, top tasks by run time."""
    times = [0.0] + [max(0.0, min(elapsed, t)) for t, _ in markers] + [elapsed]
    segs = []
    for i in range(len(times) - 1):
        a, b = times[i], times[i + 1]
        if b <= a:
            continue
        label = "start" if i == 0 else markers[i - 1][1] if i - 1 < len(markers) else "end"
        # if multiple markers share a boundary, join labels
        if i > 0:
            lab = [m[1] for m in markers if abs(m[0] - a) < 1e-9 or abs(min(elapsed, max(0.0, m[0])) - a) < 1e-9]
            if lab:
                label = " / ".join(lab)
        seg = dict(start_ms=round(a, 2), end_ms=round(b, 2), dur_ms=round(b - a, 2), label=label, cores={})
        for c in sorted({iv["core"] for iv in intervals}):
            cnt = defaultdict(float)
            for iv in intervals:
                if iv["core"] != c:
                    continue
                ov = max(0.0, min(iv["end"], b) - max(iv["start"], a))
                if ov > 0:
                    cnt[iv["task"]] += ov
            nonidle = sum(d for n, d in cnt.items() if n not in IDLE)
            seg["cores"][c] = dict(busy_pct=round(100 * nonidle / (b - a), 2),
                                   top=[(n, round(100 * d / (b - a), 1)) for n, d in sorted(cnt.items(), key=lambda kv: -kv[1])[:topn]])
        segs.append(seg)
    return segs


def build_violations(intervals, periods, budgets):
    """Per-run violations (start/end available) -- budget/period hints only."""
    by_task = defaultdict(list)
    for iv in intervals:
        by_task[iv["task"]].append(iv)
    rows = []
    for task, ivs in by_task.items():
        ivs.sort(key=lambda x: x["start"])
        b = budgets.get(task); p = periods.get(task)
        for i, iv in enumerate(ivs):
            if b and iv["dur"] > b:
                rows.append(dict(task=task, kind="over_budget", start_ms=round(iv["start"], 2), end_ms=round(iv["end"], 2),
                                 dur_ms=round(iv["dur"], 2), limit_ms=b, excess_ms=round(iv["dur"] - b, 2)))
            if p and iv["dur"] > p:
                rows.append(dict(task=task, kind="over_period_run", start_ms=round(iv["start"], 2), end_ms=round(iv["end"], 2),
                                 dur_ms=round(iv["dur"], 2), limit_ms=p, excess_ms=round(iv["dur"] - p, 2)))
            if p and i > 0:
                gap = iv["start"] - ivs[i - 1]["start"]
                if gap > 1.5 * p:
                    rows.append(dict(task=task, kind="start_slip", start_ms=round(iv["start"], 2), end_ms=round(iv["end"], 2),
                                     dur_ms=round(gap, 2), limit_ms=p, excess_ms=round(gap - p, 2)))
    rows.sort(key=lambda r: (r["start_ms"], r["task"], r["kind"]))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="analyze run-slot trace from `readmem trace`")
    ap.add_argument("trace")
    ap.add_argument("--out", default=None, help="output directory (default: <trace>.analysis)")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--budget", action="append", default=[], metavar="TASK=MS", help="run-duration budget (not a deadline miss)")
    ap.add_argument("--period", action="append", default=[], metavar="TASK=MS", help="expected period for overrun/slip hints")
    ap.add_argument("--edge", action="append", default=[], metavar="A>B", help="candidate handoff A end -> next B start")
    ap.add_argument("--handoff-window", type=float, default=200.0, help="max gap counted for --edge (ms; 0=no limit)")
    ap.add_argument("--markers", action="append", default=[], metavar="FILE", help="t_ms label lines (also inline MARK lines in trace)")
    args = ap.parse_args(argv)

    def kv(items):
        d = {}
        for it in items:
            if "=" not in it:
                raise SystemExit("bad --budget/--period: " + it)
            k, v = it.split("=", 1); d[k] = float(v)
        return d
    budgets = kv(args.budget); periods = kv(args.period)
    events, inline_markers, meta = parse_trace(args.trace)
    if not events:
        raise SystemExit("no TR events found in " + args.trace)
    markers = list(inline_markers)
    for mf in args.markers:
        markers.extend(load_markers(mf))
    markers = sorted(markers, key=lambda x: x[0])
    last_event = events[-1][0]
    elapsed = float(meta.get("elapsed_ms", 0) or 0)
    if elapsed <= 0 or elapsed < last_event:
        elapsed = last_event if last_event > 0 else 1.0
        meta["elapsed_ms"] = elapsed; meta["elapsed_ms_source"] = "last_event/first_event (no TRACE elapsed_ms)"
    else:
        meta["elapsed_ms_source"] = "TRACE elapsed_ms"
    intervals = build_intervals(events, elapsed)
    by_task = defaultdict(list)
    for iv in intervals:
        by_task[iv["task"]].append(iv)
    tasks = {n: summarize_task(v, elapsed) for n, v in by_task.items()}
    for n, st in tasks.items():
        st.update(apply_limits(n, st, periods, budgets))
    # per-core: idle/busy from run slots
    cores = {}
    for c in sorted({iv["core"] for iv in intervals}):
        ivs = [iv for iv in intervals if iv["core"] == c]
        idle = sum(iv["dur"] for iv in ivs if iv["task"] in IDLE)
        nonidle = sum(iv["dur"] for iv in ivs if iv["task"] not in IDLE)
        cnt = defaultdict(float)
        for iv in ivs:
            cnt[iv["task"]] += iv["dur"]
        nsw = sum(1 for e in events if e[2] == c) - 1
        cores[c] = dict(core=c, runs=len(ivs), idle_ms=round(idle, 2), nonidle_ms=round(nonidle, 2),
                        busy_pct=round(100 * nonidle / elapsed, 2) if elapsed else 0,
                        switches=max(0, nsw), switches_per_s=round(max(0, nsw) * 1000 / elapsed, 1) if elapsed else 0,
                        top=[(n, round(100 * d / elapsed, 1)) for n, d in sorted(cnt.items(), key=lambda kv: -kv[1])[:8]])
    edges = [edge_stats(intervals, *e.split(">", 1), args.handoff_window) for e in args.edge if ">" in e]
    segments = build_segments(intervals, markers, elapsed) if markers else []
    violations = build_violations(intervals, periods, budgets)
    out = Path(args.out) if args.out else Path(args.trace + ".analysis")
    out.mkdir(parents=True, exist_ok=True)
    # report
    lines = []
    lines.append("== trace: %s ==" % args.trace)
    lines.append("events=%d elapsed_ms=%.0f samples=%s hz=%s step_ms=%s switches=%s (%s)" % (
        len(events), elapsed, meta.get("samples", "?"), meta.get("hz", "?"), meta.get("step_ms", "?"), meta.get("switches", "?"), meta["elapsed_ms_source"]))
    lines.append("NOTE: run-slot trace only; no release/ready state -> no full deadline-miss/R=f-r attribution. Q2 is not ready.")
    lines.append("")
    lines.append("per-core (run slots; busy = non-idle share):")
    for c in sorted(cores):
        x = cores[c]; lines.append("  CPU%d busy %.1f%%  switches %d (%.1f/s)  top: %s" % (c, x["busy_pct"], x["switches"], x["switches_per_s"], ", ".join("%s %.1f%%" % t for t in x["top"])))
    lines.append("")
    lines.append("tasks (top %d by total run; runs / share%% / mean / p95 / max run ms / period median ms / start CV / max gap ms):" % args.top)
    order = sorted(tasks, key=lambda n: -tasks[n]["total_ms"])
    for n in order[:args.top]:
        t = tasks[n]
        extra = []
        for k in ("period_ms", "overrun_runs_gt_period", "max_overrun_ms", "start_slips_gt_1_5x_period", "max_start_slip_ms", "budget_ms", "over_budget_runs", "max_over_budget_ms"):
            if k in t:
                extra.append("%s=%s" % (k, t[k]))
        lines.append("  %-10s runs %-4d share %5.1f%%  run mean/p95/max %6.2f/%6.2f/%6.2f  s2s med/p95/max %6.2f/%6.2f/%6.2f  cv %.2f  gapmax %6.2f  %s" % (
            n, t["runs"], t["share_pct"], t["mean_run_ms"], t["p95_run_ms"], t["max_run_ms"],
            t["median_start_to_start_ms"], t["p95_start_to_start_ms"], t["max_start_to_start_ms"], t["start_to_start_cv"], t["max_gap_ms"], " ".join(extra)))
    if edges:
        lines.append("")
        lines.append("candidate handoffs (A end -> next B start; gap<=%.0f ms; NOT proof of dependency):" % args.handoff_window)
        for e in edges:
            lines.append("  %s: A runs %d, B runs %d, matched %d, unmatched A %d, gap min/median/p95/max %s/%s/%s/%s ms" % (
                e["edge"], e["a_runs"], e["b_runs"], e["matched"], e["unmatched_a_runs"], e["gap_min_ms"], e["gap_median_ms"], e["gap_p95_ms"], e["gap_max_ms"]))
    if segments:
        lines.append("")
        lines.append("marker-delimited segments (busy = non-idle share of segment; top tasks by run time):")
        for i, sg in enumerate(segments):
            parts = []
            for c in sorted(sg["cores"]):
                x = sg["cores"][c]
                parts.append("CPU%d %.1f%% {%s}" % (c, x["busy_pct"], ", ".join("%s %.1f%%" % t for t in x["top"])))
            lines.append("  [%d] %7.2f–%7.2f ms (%6.2f ms) %-28s | %s" % (i, sg["start_ms"], sg["end_ms"], sg["dur_ms"], sg["label"], " | ".join(parts)))
    if violations:
        lines.append("")
        lines.append("violations (budget/period hints, NOT full deadline misses; see violations.csv):")
        for v in violations[:40]:
            lines.append("  %-10s %-16s start %8.2f end %8.2f dur/gap %7.2f limit %6.2f excess %6.2f ms" % (
                v["task"], v["kind"], v["start_ms"], v["end_ms"], v["dur_ms"], v["limit_ms"], v["excess_ms"]))
        if len(violations) > 40:
            lines.append("  ... %d more in violations.csv" % (len(violations) - 40))
    lines.append("")
    lines.append("Caveats: (1) sampling resolution = step_ms and actual sleep/console jitter; (2) run duration is observed slot duration, not CPU time accounting; (3) --period overrun/slip are hints, not deadline misses; (4) --edge is temporal co-occurrence, dependency must be established separately; (5) high-rate readmem itself runs on Linux CPU3 and may add load.")
    (out / "trace-summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # JSON
    def clean(d):
        return {k: v for k, v in d.items() if not k.startswith("_")}
    js = dict(trace=args.trace, meta=meta, elapsed_ms=elapsed, cores=cores,
              tasks={n: clean(t) for n, t in tasks.items()}, edges=edges,
              markers=[dict(t_ms=round(t, 2), label=l) for t, l in markers],
              segments=segments, violations=violations,
              limits=dict(periods=periods, budgets=budgets, handoff_window_ms=args.handoff_window),
              note="run-slot trace only; no release/ready state; not a deadline-miss or CPU-queue measurement")
    (out / "trace-summary.json").write_text(json.dumps(js, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(out / "task-intervals.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["task", "core", "start_ms", "end_ms", "dur_ms"]); w.writeheader()
        for iv in intervals:
            w.writerow(dict(task=iv["task"], core=iv["core"], start_ms=round(iv["start"], 3), end_ms=round(iv["end"], 3), dur_ms=round(iv["dur"], 3)))
    vfields = ["task", "kind", "start_ms", "end_ms", "dur_ms", "limit_ms", "excess_ms"]
    with open(out / "violations.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=vfields); w.writeheader()
        for v in violations:
            w.writerow(v)
    print("\n".join(lines))
    print("\nwrote:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

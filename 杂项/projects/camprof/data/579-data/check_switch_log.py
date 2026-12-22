#!/usr/bin/env python3
"""Audit camprof TCG-plugin current-task logs without mixing vCPU counters.

Usage:
  python3 check_switch_log.py LOG [--start-ns N] [--end-ns N] [--json OUT]

The log columns are: host_ns insn_count vcpu core ptr tid name stack_top sp.
The script deliberately keeps chronological order and reports counter/ownership
violations before computing any share. host-time shares are diagnostics only;
they are not guest/real-hardware CPU occupancy.
"""
import argparse
import json
from collections import Counter

IDLE = {0: 131, 1: 132, 2: 133}


def load(path, start_ns, end_ns):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line_no, line in enumerate(f, 1):
            if not line or line.startswith("#"):
                continue
            p = line.split()
            if len(p) != 9:
                continue
            try:
                r = dict(ns=int(p[0]), insn=int(p[1]), vcpu=int(p[2]),
                         core=int(p[3]), ptr=int(p[4]), tid=int(p[5]),
                         name=p[6], stop=int(p[7]), sp=int(p[8]))
            except ValueError:
                continue
            if r["core"] not in (0, 1, 2):
                continue
            if start_ns is not None and r["ns"] < start_ns:
                continue
            if end_ns is not None and r["ns"] > end_ns:
                continue
            r["line"] = line_no
            rows.append(r)
    # File order is the serialization order under the plugin mutex. Do not sort
    # by the vCPU-local instruction counter.
    rows.sort(key=lambda r: (r["ns"], r["line"]))
    return rows


def audit_core(core, rows):
    valid = [r for r in rows if r["ptr"] and r["tid"]]
    writers = Counter(r["vcpu"] for r in rows)
    mismatch = sum(r["vcpu"] != core + 1 for r in rows)
    valid_mismatch = sum(r["vcpu"] != core + 1 for r in valid)
    neg = zero = pos = cross = 0
    insn_run = Counter()
    host_run = Counter()
    names = {}
    for a, b in zip(valid, valid[1:]):
        d = b["insn"] - a["insn"]
        dh = b["ns"] - a["ns"]
        if a["vcpu"] != b["vcpu"]:
            cross += 1
        if d < 0:
            neg += 1
        elif d == 0:
            zero += 1
        else:
            pos += 1
            insn_run[a["tid"]] += d
        if dh > 0:
            host_run[a["tid"]] += dh
        names[a["tid"]] = a["name"]
    if valid:
        names[valid[-1]["tid"]] = valid[-1]["name"]
    host_total = valid[-1]["ns"] - valid[0]["ns"] if len(valid) > 1 else 0
    insn_span = valid[-1]["insn"] - valid[0]["insn"] if len(valid) > 1 else 0
    idle = IDLE[core]
    out = dict(
        core=core,
        rows=len(rows), valid_rows=len(valid),
        writers=dict(sorted(writers.items())),
        expected_vcpu=core + 1,
        writer_mismatch=mismatch,
        writer_mismatch_pct=round(100.0 * mismatch / len(rows), 4) if rows else None,
        valid_writer_mismatch=valid_mismatch,
        valid_writer_mismatch_pct=round(100.0 * valid_mismatch / len(valid), 4) if valid else None,
        intervals=max(0, len(valid) - 1), cross_vcpu_intervals=cross,
        negative_deltas=neg, zero_deltas=zero, positive_deltas=pos,
        insn_span_chronological=insn_span,
        host_span_s=round(host_total / 1e9, 6) if host_total else 0,
        top_insn=[], top_host_time=[],
        non_idle_insn_share_pct=None,
        non_idle_host_time_share_pct=None,
    )
    if insn_span > 0:
        out["non_idle_insn_share_pct"] = round(
            100.0 * (insn_span - insn_run.get(idle, 0)) / insn_span, 4)
        out["top_insn"] = [dict(tid=t, name=names.get(t, ""), insns=n,
                                share_pct=round(100.0 * n / insn_span, 4))
                           for t, n in insn_run.most_common(10)]
    if host_total > 0:
        out["non_idle_host_time_share_pct"] = round(
            100.0 * (host_total - host_run.get(idle, 0)) / host_total, 4)
        out["top_host_time"] = [dict(tid=t, name=names.get(t, ""), host_ns=n,
                                     share_pct=round(100.0 * n / host_total, 4))
                                for t, n in host_run.most_common(10)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--start-ns", type=int)
    ap.add_argument("--end-ns", type=int)
    ap.add_argument("--json")
    args = ap.parse_args()
    rows = load(args.log, args.start_ns, args.end_ns)
    result = dict(log=args.log, start_ns=args.start_ns, end_ns=args.end_ns,
                  rows=len(rows),
                  cores=[audit_core(c, [r for r in rows if r["core"] == c])
                         for c in (0, 1, 2)])
    spans = [c["insn_span_chronological"] for c in result["cores"]]
    result["identical_chronological_spans"] = len(set(spans)) == 1
    text = json.dumps(result, ensure_ascii=False, indent=1)
    print(text)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()

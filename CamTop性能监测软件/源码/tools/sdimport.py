#!/usr/bin/env python3
"""Import CamTop SD offline recorder files from a mounted SD card into the
CamTop log folder (~/CamTop记录 by default) so they appear in 日志回放.

Reads CAMRECL.BIN (live CSV) and CAMRECT.BIN (task CSV) written by camrec,
trims trailing zero padding, verifies the CamTop CSV header, and writes
CamTop-SD实时-<stamp>.csv / CamTop-SD任务-<stamp>.csv.

Usage: sdimport.py <volume-mount-path> [--out DIR] [--stamp YYYYMMDD-HHMMSS]
"""
import argparse
import datetime
import sys
from pathlib import Path

LIVE = "CAMRECL.BIN"
TASK = "CAMRECT.BIN"
LIVE_HEADER = "time,uptime_s,linux_busy_pct,linux_mem_pct,linux_mem_avail_kb,linux_mem_total_kb,load1,load5,load15,threads,running,rtos_cpu0_pct,rtos_cpu1_pct,rtos_cpu2_pct,rtos_clock_before,rtos_clock_after,idle0,idle1,idle2,mem_free_kb,mem_buffers_kb,mem_cached_kb,swap_total_kb,swap_free_kb,anon_kb,slab_kb,cma_free_kb,note"
TASK_HEADER = "window_id,window_start,window_end,linux_busy_pct,linux_mem_pct,clock_delta,slot,TID,name,core,priority,a_ticks,b_ticks,busy_pct,stack_used,stack_size,idle,stale,entry,status"


def read_trim(p: Path):
    if not p.exists():
        return None
    data = p.read_bytes()
    data = data.rstrip(b"\0")
    if not data:
        return b""
    # keep only complete lines
    idx = data.rfind(b"\n")
    if idx < 0:
        return b""
    return data[:idx + 1]


def import_one(p: Path, header: str, out_dir: Path, out_name: str):
    data = read_trim(p)
    if not data:
        print(f"skip {p.name}: missing or empty")
        return None
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    if not lines or lines[0] != header:
        print(f"skip {p.name}: unexpected header (first line: {lines[0][:80] if lines else ''!r})")
        return None
    bad = 0
    for i, l in enumerate(lines[1:], 1):
        if l.count(",") != header.count(","):
            bad += 1
            if bad <= 2:
                print(f"  {p.name} line {i}: {l.count(',') + 1} columns (expected {header.count(',') + 1})")
    if bad:
        print(f"  {p.name}: {bad} malformed rows kept as-is (CamTop parser will skip/blank them)")
    out = out_dir / out_name
    out.write_bytes(data)
    print(f"imported {p.name} -> {out} ({len(lines) - 1} rows, {len(data)} bytes)")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("volume", help="mounted SD card path (or a directory containing CAMRECL.BIN/CAMRECT.BIN)")
    ap.add_argument("--out", default=str(Path.home() / "CamTop记录"))
    ap.add_argument("--stamp", default=None)
    a = ap.parse_args()
    src = Path(a.volume)
    if not src.is_dir():
        raise SystemExit(f"not a directory: {src}")
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = a.stamp or datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    got = 0
    r = import_one(src / LIVE, LIVE_HEADER, out_dir, f"CamTop-SD实时-{stamp}.csv")
    if r:
        got += 1
    r = import_one(src / TASK, TASK_HEADER, out_dir, f"CamTop-SD任务-{stamp}.csv")
    if r:
        got += 1
    if not got:
        raise SystemExit("nothing imported (CAMRECL.BIN / CAMRECT.BIN missing, empty, or wrong header)")
    print(f"done: {got} file(s) -> {out_dir}")
    print("open CamTop -> 日志回放 to view")


if __name__ == "__main__":
    main()

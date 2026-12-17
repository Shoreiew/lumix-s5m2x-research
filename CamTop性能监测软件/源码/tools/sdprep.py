#!/usr/bin/env python3
"""Prepare an SD card for CamTop SD offline recording (plan B).

Creates two placeholder files on the mounted SD volume:
  CAMRECL.BIN  (live  CSV, default 4 MiB)
  CAMRECT.BIN  (task  CSV, default 16 MiB)
The camera-side camrec resolves these files on exFAT by name and writes CSV
directly into their clusters via DFS. Run this on the Mac, eject safely, put the
card in the camera, then run `camrec <seconds>` via the console.

Usage: sdprep.py <volume-mount-path> [--live-mb 4] [--task-mb 16] [--force]
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

LIVE = "CAMRECL.BIN"
TASK = "CAMRECT.BIN"


def make_zero_file(p: Path, mb: int, force: bool):
    size = int(mb * 1024 * 1024)
    if p.exists():
        if not force:
            raise SystemExit(f"{p} exists; pass --force to overwrite")
        if p.stat().st_size == size:
            print(f"keep existing {p.name} ({size} bytes)")
            return
    chunk = b"\0" * (1024 * 1024)
    with open(p, "wb") as f:
        left = size
        while left > 0:
            n = min(left, len(chunk))
            f.write(chunk[:n])
            left -= n
        f.flush()
        os.fsync(f.fileno())
    print(f"created {p.name} ({size} bytes)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("volume", help="mounted SD card path, e.g. /Volumes/LUMIX")
    ap.add_argument("--live-mb", type=int, default=4)
    ap.add_argument("--task-mb", type=int, default=16)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    vol = Path(a.volume)
    if not vol.is_dir():
        raise SystemExit(f"not a directory: {vol}")
    need = (a.live_mb + a.task_mb) * 1024 * 1024
    free = shutil.disk_usage(vol).free
    if free < need + 8 * 1024 * 1024:
        raise SystemExit(f"not enough free space: need {need >> 20} MiB + 8 MiB, free {free >> 20} MiB")
    make_zero_file(vol / LIVE, a.live_mb, a.force)
    make_zero_file(vol / TASK, a.task_mb, a.force)
    est_live = a.live_mb * 1024 * 1024 // 120  # ~120 B/s
    est_task = a.task_mb * 1024 * 1024 // 8000  # ~8 KB/s at 10s windows
    print(f"expected capacity: live ~{est_live}s, task ~{est_task}s (both limited by first full file)")
    print("next:")
    print("  1) eject the card from the Mac")
    print("  2) insert into the camera, normal boot (04da:2380 console)")
    print("  3) upload camrec once if /tmp/camrec is missing, then run: /tmp/camrec 600")
    print("  4) operate the camera; reconnect/stop or wait for duration")
    print("  5) take the card out, insert into the Mac, run: sdimport.py <volume>")


if __name__ == "__main__":
    main()

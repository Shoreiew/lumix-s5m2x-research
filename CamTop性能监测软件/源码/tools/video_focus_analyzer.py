#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""video_focus_analyzer.py -- 相机录像的帧节奏/重复帧 + 对焦清晰度离线分析（只读）。

用途（不依赖 PTP / HDMI 采集卡）：
  * 视频流畅度：解析 MP4/MOV 视频轨 stts 帧时长（PTS 间隔），报告帧数、fps、
    间隔 min/median/max/p95、>1.5x 中位间隔的“时序空洞”、最大间隔；
    同时用逐帧内容差（MAD / dHash）检测重复（冻结）帧与最长冻结段。
  * 合焦时间 / 追焦保持率：在 ROI（固定区域，或 --track 模板跟踪运动目标）上
    逐帧算 Laplacian 方差 / Tenengrad 清晰度；以 p95 的 hi/lo 比例作阈值：
      - in-focus 帧占比（追焦保持率代理）
      - 清晰度跌落→恢复事件（合焦/重锁时间代理）：低于 hi 起，到连续 >=hi 为止
    输出逐帧 CSV、summary.json / summary.txt（可选 SVG 曲线）。
  * 注意：清晰度是“画面是否清晰”的代理，不等于相机内部 AFStatus；静态/低纹理
    场景的基线需先校准。测量时应固定镜头/曝光/帧率/目标，按同一步骤重复。

依赖：Python 3 + OpenCV（.venv-mac）+ numpy。无 ffmpeg 也可用（cv2 解码）。
用法：
  python work/camprof/camtop/tools/video_focus_analyzer.py \
      --video clip.MOV --mode af-s --label hist_on_1080p60 \
      --roi 0.25,0.25,0.5,0.5 --out out_dir
  python ... --video track.mp4 --mode tracking --track --roi 0.3,0.3,0.25,0.25
"""
import argparse
import csv
import json
import math
import statistics
import struct
import sys
from pathlib import Path

import cv2
import numpy as np


# ----------------------------------------------------------------------------
# minimal MP4/MOV box parser (reads only moov; safe for large files)
# ----------------------------------------------------------------------------
def _boxes(data, start=0, end=None):
    end = len(data) if end is None else end
    out = []
    o = start
    while o + 8 <= end:
        sz = struct.unpack_from(">I", data, o)[0]
        typ = data[o + 4:o + 8]
        hdr = 8
        if sz == 1:
            if o + 16 > end:
                break
            sz = struct.unpack_from(">Q", data, o + 8)[0]
            hdr = 16
        elif sz == 0:
            sz = end - o
        if sz < hdr or o + sz > end:
            break
        out.append((typ, o + hdr, o + sz))
        o += sz
    return out


def _find(data, start, end, typ):
    for t, p, e in _boxes(data, start, end):
        if t == typ:
            return p, e
    return None


def _read_moov(path):
    """Return raw moov bytes without loading mdat."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        total = f.tell()
        pos = 0
        while pos + 8 <= total:
            f.seek(pos)
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            sz, typ = struct.unpack(">I4s", hdr)
            hdr_len = 8
            if sz == 1:
                sz = struct.unpack(">Q", f.read(8))[0]
                hdr_len = 16
            elif sz == 0:
                sz = total - pos
            if sz < hdr_len:
                break
            if typ == b"moov":
                f.seek(pos + hdr_len)
                return f.read(sz - hdr_len)
            pos += sz
    raise ValueError("moov box not found: %s" % path)


def parse_video_track(path):
    moov = _read_moov(path)
    tracks = []
    for typ, p, e in _boxes(moov):
        if typ != b"trak":
            continue
        tr = {"handler": None}
        h = _find(moov, p, e, b"mdia")
        if not h:
            continue
        mdia_p, mdia_e = h
        hd = _find(moov, mdia_p, mdia_e, b"hdlr")
        if hd:
            tr["handler"] = moov[hd[0] + 8:hd[0] + 12].decode("ascii", "replace")
        md = _find(moov, mdia_p, mdia_e, b"mdhd")
        if md:
            v = moov[md[0]]
            off = md[0] + 4
            if v == 1:
                ts = struct.unpack_from(">I", moov, off + 16)[0]
                dur = struct.unpack_from(">Q", moov, off + 20)[0]
            else:
                ts = struct.unpack_from(">I", moov, off + 8)[0]
                dur = struct.unpack_from(">I", moov, off + 12)[0]
            tr["timescale"] = ts
            tr["duration_ticks"] = dur
            tr["duration_s"] = dur / ts if ts else None
        minf = _find(moov, mdia_p, mdia_e, b"minf")
        if minf:
            stbl = _find(moov, minf[0], minf[1], b"stbl")
            if stbl:
                st = stbl[0]
                se = stbl[1]
                stts = _find(moov, st, se, b"stts")
                if stts:
                    cnt = struct.unpack_from(">I", moov, stts[0] + 4)[0]
                    ents = []
                    for i in range(cnt):
                        n, d = struct.unpack_from(">II", moov, stts[0] + 8 + i * 8)
                        ents.append((n, d))
                    tr["stts"] = ents
                stsz = _find(moov, st, se, b"stsz")
                if stsz:
                    tr["sample_count"] = struct.unpack_from(">I", moov, stsz[0] + 8)[0]
                stss = _find(moov, st, se, b"stss")
                if stss:
                    tr["sync_samples"] = struct.unpack_from(">I", moov, stss[0] + 4)[0]
        tracks.append(tr)
    vids = [t for t in tracks if t.get("handler") == "vide"]
    if not vids:
        raise ValueError("no video track in %s (tracks=%s)" % (path, [t.get("handler") for t in tracks]))
    return vids[0], tracks


def timing_from_track(tr):
    ts = tr.get("timescale") or 0
    ents = tr.get("stts") or []
    deltas = []
    for n, d in ents:
        deltas.extend([d] * n)
    if not deltas or not ts:
        return None
    med = statistics.median(deltas)
    ms = [d * 1000.0 / ts for d in deltas]
    # cumulative PTS (decode order; camera AVC typically has no B-frame reorder here)
    pts = [0.0]
    for d in ms[:-1]:
        pts.append(pts[-1] + d)
    nonmode = [(i, d) for i, d in enumerate(ms) if abs(d - med * 1000.0 / ts) > max(0.05, med * 1000.0 / ts * 0.05)]
    gaps = [(i, d) for i, d in enumerate(ms) if d > med * 1000.0 / ts * 1.5]
    return {
        "timescale": ts,
        "frame_count": len(deltas),
        "stts_entries": len(ents),
        "stts_first": ents[:6],
        "nominal_fps": round(ts / med, 4),
        "median_interval_ms": round(statistics.median(ms), 3),
        "min_interval_ms": round(min(ms), 3),
        "max_interval_ms": round(max(ms), 3),
        "jitter_stdev_ms": round(statistics.pstdev(ms), 3) if len(ms) > 1 else 0.0,
        "nonmode_intervals": len(nonmode),
        "gaps_gt_1_5x": len(gaps),
        "largest_gaps": [{"frame": i, "interval_ms": round(d, 2), "t_s": round(pts[i], 3)} for i, d in gaps[:20]],
        "duration_s": round(sum(ms) / 1000.0, 3),
    }


# ----------------------------------------------------------------------------
# image metrics
# ----------------------------------------------------------------------------
def sharpness(gray_roi):
    """Laplacian variance + Tenengrad (Sobel energy)."""
    if gray_roi is None or gray_roi.size == 0:
        return 0.0, 0.0
    g = gray_roi
    if max(g.shape[:2]) > 720:
        s = 720.0 / max(g.shape[:2])
        g = cv2.resize(g, (max(1, int(g.shape[1] * s)), max(1, int(g.shape[0] * s))), interpolation=cv2.INTER_AREA)
    g = g.astype(np.float32)
    lap = cv2.Laplacian(g, cv2.CV_32F, ksize=3)
    lapv = float(lap.var())
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    ten = float(np.mean(gx * gx + gy * gy))
    return round(lapv, 3), round(ten, 3)


def dhash(gray_small):
    """64-bit difference hash of a small grayscale frame."""
    g = cv2.resize(gray_small, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (g[:, 1:] > g[:, :-1]).astype(np.uint8).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def mad(a, b):
    return float(np.mean(np.abs(a.astype(np.float32) - b.astype(np.float32))))


# ----------------------------------------------------------------------------
# ROI tracking (template matching; for a moving high-contrast target)
# ----------------------------------------------------------------------------
class Tracker:
    def __init__(self, roi_px, template_frame, margin, update):
        self.initial = tuple(roi_px)  # x,y,w,h
        self.roi = tuple(roi_px)
        self.template = None
        self.template_frame = template_frame
        self.margin = margin
        self.update = update
        self.scores = []

    def step(self, gray, idx):
        H, W = gray.shape[:2]
        x, y, w, h = self.roi
        if idx == self.template_frame or self.template is None:
            self.template = gray[y:y + h, x:x + w].copy()
            self.scores.append(1.0)
            return (x, y, w, h), 1.0
        m = int(round(max(w, h) * self.margin))
        x0 = max(0, x - m); y0 = max(0, y - m)
        x1 = min(W, x + w + m); y1 = min(H, y + h + m)
        search = gray[y0:y1, x0:x1]
        if search.shape[0] < h or search.shape[1] < w:
            self.scores.append(0.0)
            return (x, y, w, h), 0.0
        res = cv2.matchTemplate(search, self.template, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        nx = x0 + loc[0]; ny = y0 + loc[1]
        self.roi = (nx, ny, w, h)
        score = float(score)
        self.scores.append(score)
        if self.update and idx % self.update == 0 and score >= 0.65:
            self.template = gray[ny:ny + h, nx:nx + w].copy()
        return self.roi, score


# ----------------------------------------------------------------------------
# main analysis
# ----------------------------------------------------------------------------
def parse_roi(s):
    parts = [float(x) for x in s.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("ROI must be x,y,w,h (normalized 0..1)")
    return parts


def main(argv=None):
    ap = argparse.ArgumentParser(description="recorded-video frame timing + focus sharpness analyzer")
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--label", default=None)
    ap.add_argument("--mode", choices=["generic", "af-s", "tracking"], default="generic")
    ap.add_argument("--roi", type=parse_roi, default=[0.25, 0.25, 0.5, 0.5], help="x,y,w,h normalized")
    ap.add_argument("--track", action="store_true", help="template-track moving target inside ROI")
    ap.add_argument("--template-frame", type=int, default=0)
    ap.add_argument("--search-margin", type=float, default=0.5)
    ap.add_argument("--template-update", type=int, default=0)
    ap.add_argument("--dup-mad", type=float, default=0.20, help="duplicate/freeze threshold: mean abs diff (0..255)")
    ap.add_argument("--hi", type=float, default=0.75, help="in-focus threshold = hi * p95(sharpness)")
    ap.add_argument("--lo", type=float, default=0.35, help="dip onset = lo * p95(sharpness), for af-s events")
    ap.add_argument("--min-run-ms", type=float, default=80.0, help="min out-of-focus run for event reporting")
    ap.add_argument("--max-frames", type=int, default=0, help="limit frames (0=all)")
    args = ap.parse_args(argv)

    vp = Path(args.video).resolve()
    label = args.label or vp.stem
    out = Path(args.out).resolve() if args.out else (vp.parent / (vp.stem + "_analysis"))
    out.mkdir(parents=True, exist_ok=True)

    tr, _all = parse_video_track(vp)
    timing = timing_from_track(tr)
    cap = cv2.VideoCapture(str(vp))
    if not cap.isOpened():
        raise SystemExit("cannot open video: %s" % vp)
    fps = cap.get(cv2.CAP_PROP_FPS) or (timing["nominal_fps"] if timing else 0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    rx, ry, rw, rh = args.roi
    roi_px = (int(round(rx * w)), int(round(ry * h)), max(8, int(round(rw * w))), max(8, int(round(rh * h))))
    tracker = Tracker(roi_px, args.template_frame, args.search_margin, args.template_update) if args.track else None

    rows = []
    prev_small = None; prev_hash = None
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if args.max_frames and idx >= args.max_frames:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        # content difference on a common small scale (independent of ROI)
        small = cv2.resize(gray, (160, 90), interpolation=cv2.INTER_AREA)
        hsh = dhash(small)
        div = 0.0; hd = 0
        if prev_small is not None:
            div = mad(small, prev_small)
            hd = bin(hsh ^ prev_hash).count("1")
        prev_small = small; prev_hash = hsh
        # ROI / tracking
        score = None
        if tracker is not None:
            (x, y, ww, hh), score = tracker.step(gray, idx)
        else:
            x, y, ww, hh = roi_px
        rx0 = max(0, min(w - 1, int(x))); ry0 = max(0, min(h - 1, int(y)))
        rx1 = max(rx0 + 1, min(w, int(x + ww))); ry1 = max(ry0 + 1, min(h, int(y + hh)))
        lap, ten = sharpness(gray[ry0:ry1, rx0:rx1])
        t = (idx / fps) if fps else idx * 0.001
        row = dict(frame=idx, t_s=round(t, 4), lap_var=lap, tenengrad=ten,
                   roi_x=rx0, roi_y=ry0, roi_w=rx1 - rx0, roi_h=ry1 - ry0,
                   mad_prev=round(div, 4), dhash_hamming=hd, track_score=("" if score is None else round(score, 4)))
        rows.append(row)
        idx += 1
    cap.release()
    if not rows:
        raise SystemExit("no frames decoded")

    # ---- timing / duplicates ----
    durs = timing["median_interval_ms"] if timing else (1000.0 / fps if fps else 0.0)
    mad_arr = np.array([r["mad_prev"] for r in rows[1:]], dtype=np.float64)
    dup_flags = [False] + [bool(m < args.dup_mad) for m in mad_arr]
    # runs of duplicate frames
    runs = []; cur = 0
    for i, d in enumerate(dup_flags):
        if d and i > 0:
            cur += 1
        else:
            if cur:
                runs.append((i - cur, cur))
            cur = 0
    if cur:
        runs.append((len(dup_flags) - cur, cur))
    longest_run = max(runs, key=lambda z: z[1]) if runs else (0, 0)
    # ---- sharpness thresholds ----
    lap = np.array([r["lap_var"] for r in rows], dtype=np.float64)
    ten = np.array([r["tenengrad"] for r in rows], dtype=np.float64)
    p95 = float(np.percentile(lap, 95)); p50 = float(np.percentile(lap, 50)); mx = float(lap.max()); mn = float(lap.min())
    hi_thr = args.hi * p95; lo_thr = args.lo * p95
    in_focus = [bool(v >= hi_thr) for v in lap]
    # runs below hi threshold
    bad_runs = []; cur = None
    for i, okf in enumerate(in_focus):
        if not okf:
            if cur is None: cur = i
        else:
            if cur is not None:
                bad_runs.append((cur, i - 1)); cur = None
    if cur is not None: bad_runs.append((cur, len(in_focus) - 1))
    min_run_frames = max(1, int(round(args.min_run_ms / 1000.0 * fps))) if fps else 1
    bad_runs = [(a, b) for a, b in bad_runs if (b - a + 1) >= min_run_frames]
    # af-s events: dip below lo, then recover to hi for 2 consecutive frames
    events = []
    if args.mode == "af-s":
        i = 0; n = len(lap)
        while i < n:
            if lap[i] < lo_thr:
                start = i
                j = i
                while j + 1 < n and lap[j + 1] < hi_thr:
                    j += 1
                k = j + 1
                # require 2 consecutive in-focus frames
                while k + 1 < n and not (lap[k] >= hi_thr and lap[k + 1] >= hi_thr):
                    k += 1
                if k + 1 < n:
                    min_idx = i + int(np.argmin(lap[i:j + 1]))
                    events.append(dict(start_s=round(rows[start]["t_s"], 3), min_s=round(rows[min_idx]["t_s"], 3),
                                       recover_s=round(rows[k]["t_s"], 3), recovery_ms=round((rows[k]["t_s"] - rows[start]["t_s"]) * 1000.0, 1),
                                       from_min_ms=round((rows[k]["t_s"] - rows[min_idx]["t_s"]) * 1000.0, 1),
                                       min_lap=round(float(lap[start:j + 1].min()), 2), recover_lap=round(float(lap[k]), 2)))
                    i = k + 2
                else:
                    break
            else:
                i += 1
    # ---- summary ----
    summary = {
        "label": label, "video": str(vp), "video_bytes": vp.stat().st_size,
        "decoded": {"width": w, "height": h, "fps": round(float(fps), 4), "frames": len(rows)},
        "container": timing,
        "frame_count_match": (timing["frame_count"] == len(rows)) if timing else None,
        "smoothness": {
            "dup_mad_threshold": args.dup_mad,
            "dup_frames": int(sum(1 for x in dup_flags if x)), "dup_pct": round(100.0 * sum(1 for x in dup_flags if x) / len(rows), 2),
            "longest_dup_run_frames": int(longest_run[1]), "longest_dup_run_ms": round(longest_run[1] * durs, 1),
            "mad_prev_p1": round(float(np.percentile(mad_arr, 1)), 4), "mad_prev_p5": round(float(np.percentile(mad_arr, 5)), 4),
            "mad_prev_median": round(float(np.median(mad_arr)), 4), "mad_prev_p95": round(float(np.percentile(mad_arr, 95)), 4),
            "dhash_hamming_p1": int(np.percentile(np.array([r["dhash_hamming"] for r in rows[1:]]), 1)),
            "dhash_hamming_median": int(np.median([r["dhash_hamming"] for r in rows[1:]])),
        },
        "sharpness": {
            "roi_normalized": args.roi, "roi_px": list(roi_px), "track": bool(args.track),
            "p50": round(p50, 2), "p95": round(p95, 2), "max": round(mx, 2), "min": round(mn, 2),
            "hi_threshold": round(hi_thr, 2), "lo_threshold": round(lo_thr, 2),
            "in_focus_frames": int(sum(1 for x in in_focus if x)),
            "in_focus_pct": round(100.0 * sum(1 for x in in_focus if x) / len(rows), 2),
            "out_of_focus_runs": [{"start_s": round(rows[a]["t_s"], 3), "end_s": round(rows[b]["t_s"], 3), "duration_ms": round((b - a + 1) * durs, 1)} for a, b in bad_runs][:50],
            "out_of_focus_total_ms": round(sum((b - a + 1) for a, b in bad_runs) * durs, 1),
            "af_s_events": events,
            "af_s_recovery_ms_mean": round(statistics.mean(e["recovery_ms"] for e in events), 1) if events else None,
            "af_s_recovery_ms_median": round(statistics.median(e["recovery_ms"] for e in events), 1) if events else None,
        },
    }
    if args.track:
        sc = [r["track_score"] for r in rows if r["track_score"] != ""]
        summary["tracking"] = {"scores_mean": round(float(np.mean(sc)), 3), "scores_min": round(float(np.min(sc)), 3),
                               "low_score_frames": int(sum(1 for x in sc if x < 0.5)), "frames": len(sc)}
        # motion continuity: target displacement per frame (for a constant-speed moving target)
        centers = [(r["roi_x"] + r["roi_w"] / 2.0, r["roi_y"] + r["roi_h"] / 2.0) for r in rows]
        steps = [round(math.hypot(centers[i][0] - centers[i - 1][0], centers[i][1] - centers[i - 1][1]), 3) for i in range(1, len(centers))]
        if steps:
            med_step = float(np.median(steps)); max_step = float(np.max(steps))
            jumps = [(i + 1, rows[i + 1]["t_s"], d) for i, d in enumerate(steps) if d > max(1.0, 1.75 * med_step)]
            zeros = [(i + 1, rows[i + 1]["t_s"]) for i, d in enumerate(steps) if d < 0.25 * med_step]
            summary["tracking"].update({
                "step_px_median": round(med_step, 2), "step_px_max": round(max_step, 2),
                "step_jumps_gt_1_75x": len(jumps), "step_jumps": [{"frame": f, "t_s": t, "step_px": d} for f, t, d in jumps[:20]],
                "step_near_zero": len(zeros), "step_near_zero_frames": [{"frame": f, "t_s": t} for f, t in zeros[:20]],
            })
    # ---- write outputs ----
    with open(out / (label + "_frames.csv"), "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys())); wr.writeheader(); wr.writerows(rows)
    (out / (label + "_summary.json")).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "== %s ==" % label, "video: %s" % vp, "size: %dx%d  fps: %.4f  decoded frames: %d (container %s)" % (
            w, h, fps, len(rows), timing["frame_count"] if timing else "?"),
        "timing: median %.2f ms, min %.2f, max %.2f, >1.5x gaps %d, nonmode %d" % (
            timing["median_interval_ms"], timing["min_interval_ms"], timing["max_interval_ms"], timing["gaps_gt_1_5x"], timing["nonmode_intervals"]) if timing else "timing: n/a",
        "dup/freeze (MAD<%.2f): %d frames (%.2f%%), longest %d frames / %.1f ms" % (
            args.dup_mad, summary["smoothness"]["dup_frames"], summary["smoothness"]["dup_pct"], longest_run[1], summary["smoothness"]["longest_dup_run_ms"]),
        "sharpness: p50 %.2f  p95 %.2f  max %.2f  hi %.2f  lo %.2f" % (p50, p95, mx, hi_thr, lo_thr),
        "in-focus: %d/%d (%.2f%%)  out-of-focus runs: %d, total %.1f ms" % (
            summary["sharpness"]["in_focus_frames"], len(rows), summary["sharpness"]["in_focus_pct"], len(bad_runs), summary["sharpness"]["out_of_focus_total_ms"]),
    ]
    if args.mode == "af-s":
        lines.append("af-s events: %d  recovery ms mean=%s median=%s" % (len(events), summary["sharpness"]["af_s_recovery_ms_mean"], summary["sharpness"]["af_s_recovery_ms_median"]))
        for e in events[:20]:
            lines.append("  event: start %.2fs -> recover %.2fs  (%.1f ms)  min %.1f" % (e["start_s"], e["recover_s"], e["recovery_ms"], e["min_lap"]))
    if args.track:
        t = summary["tracking"]; lines.append("tracking: score mean %.3f min %.3f low(<0.5) %d/%d" % (t["scores_mean"], t["scores_min"], t["low_score_frames"], t["frames"]))
        lines.append("motion step: median %.2f px, max %.2f px, jumps>1.75x median: %d, near-zero: %d" % (t.get("step_px_median", 0), t.get("step_px_max", 0), t.get("step_jumps_gt_1_75x", 0), t.get("step_near_zero", 0)))
    (out / (label + "_summary.txt")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("wrote:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

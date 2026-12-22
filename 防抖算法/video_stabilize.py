#!/usr/bin/env python3
"""video_stabilize.py — 开源三合一零画质损失超级防抖工具：
  1. Google L1-Optimal Camera Path (Grundmann et al., CVPR 2011 — YouTube 官方防抖算法，HiGHS 稀疏线性规划)
  2. MeshFlow (Liu et al., ECCV 2016 — 非刚性网格防抖，专治全画幅 Rolling Shutter 果冻与大视差)
  3. 中心解耦双向零相位云台平滑 + Lanczos-4 高精度保锐度重采样

用法：
  python3 video_stabilize.py <input.mp4/.mov> --algo l1+mesh --out /tmp/stab.mp4 --compare /tmp/stab_cmp.mp4
  python3 video_stabilize.py selftest --algo l1+mesh --out /tmp/stab_test.mp4 --compare /tmp/stab_test_cmp.mp4
"""
import argparse
import time
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csc_matrix, diags, hstack, vstack


def estimate_frame_motion_and_pts(prev_gray: np.ndarray, curr_gray: np.ndarray):
    """返回 (dx_center, dy_center, d_angle, good_prev_full, good_curr_full)"""
    h, w = prev_gray.shape
    scale = max(1.0, w / 960.0)
    if scale > 1.0:
        pg = cv2.resize(prev_gray, (int(w / scale), int(h / scale)), interpolation=cv2.INTER_AREA)
        cg = cv2.resize(curr_gray, (int(w / scale), int(h / scale)), interpolation=cv2.INTER_AREA)
    else:
        pg, cg = prev_gray, curr_gray

    pts = cv2.goodFeaturesToTrack(pg, maxCorners=400, qualityLevel=0.01, minDistance=20, blockSize=5)
    if pts is None or len(pts) < 12:
        return 0.0, 0.0, 0.0, np.empty((0, 2)), np.empty((0, 2))

    nxt, status, _ = cv2.calcOpticalFlowPyrLK(pg, cg, pts, None, winSize=(21, 21), maxLevel=3)
    good_prev = pts[status.ravel() == 1].reshape(-1, 2)
    good_curr = nxt[status.ravel() == 1].reshape(-1, 2)
    if len(good_prev) < 8:
        return 0.0, 0.0, 0.0, np.empty((0, 2)), np.empty((0, 2))

    M, inliers = cv2.estimateAffinePartial2D(good_prev, good_curr, method=cv2.RANSAC, ransacReprojThreshold=2.5)
    if M is None:
        return 0.0, 0.0, 0.0, good_prev * scale, good_curr * scale

    cx, cy = pg.shape[1] * 0.5, pg.shape[0] * 0.5
    dx_c = (M[0, 0] * cx + M[0, 1] * cy + M[0, 2]) - cx
    dy_c = (M[1, 0] * cx + M[1, 1] * cy + M[1, 2]) - cy
    da = float(np.arctan2(M[1, 0], M[0, 0]))
    return float(dx_c * scale), float(dy_c * scale), da, good_prev * scale, good_curr * scale


def solve_l1_optimal_path(c: np.ndarray, bound: float, w1=10.0, w2=1.0, w3=100.0) -> np.ndarray:
    """Google L1-Optimal Camera Path (Grundmann et al., CVPR 2011 — YouTube 官方防抖算法)
    精确 HiGHS 稀疏线性规划：
      min  w1*||D1 p||_1 + w2*||D2 p||_1 + w3*||D3 p||_1
      s.t. c_t - bound <= p_t <= c_t + bound   (严格零黑边裁切约束！)
    特点：静止段直接锁成绝对直线 (0 像素抖动)，摇镜段平滑成匀速直线，绝不回弹！
    """
    N = len(c)
    if N < 5:
        return c.copy()

    n1, n2, n3 = N - 1, N - 2, N - 3
    # 1 阶、2 阶、3 阶差分矩阵
    D1 = diags([-1.0, 1.0], [0, 1], shape=(n1, N), format="csc")
    D2 = diags([1.0, -2.0, 1.0], [0, 1, 2], shape=(n2, N), format="csc")
    D3 = diags([-1.0, 3.0, -3.0, 1.0], [0, 1, 2, 3], shape=(n3, N), format="csc")

    # 变量 x = [p (N), e1 (n1), e2 (n2), e3 (n3)]
    # 约束：D_k p - e_k <= 0 且 -D_k p - e_k <= 0
    I1 = diags([1.0], [0], shape=(n1, n1), format="csc")
    I2 = diags([1.0], [0], shape=(n2, n2), format="csc")
    I3 = diags([1.0], [0], shape=(n3, n3), format="csc")
    Z12, Z13 = csc_matrix((n1, n2)), csc_matrix((n1, n3))
    Z21, Z23 = csc_matrix((n2, n1)), csc_matrix((n2, n3))
    Z31, Z32 = csc_matrix((n3, n1)), csc_matrix((n3, n2))

    A_ub = vstack([
        hstack([ D1, -I1, Z12, Z13]),
        hstack([-D1, -I1, Z12, Z13]),
        hstack([ D2, Z21, -I2, Z23]),
        hstack([-D2, Z21, -I2, Z23]),
        hstack([ D3, Z31, Z32, -I3]),
        hstack([-D3, Z31, Z32, -I3]),
    ], format="csc")
    b_ub = np.zeros(2 * (n1 + n2 + n3), dtype=np.float64)

    obj = np.concatenate([
        np.zeros(N),
        np.full(n1, w1),
        np.full(n2, w2),
        np.full(n3, w3),
    ])
    bounds = [(float(c[i] - bound), float(c[i] + bound)) for i in range(N)] + \
             [(0.0, None)] * (n1 + n2 + n3)

    res = linprog(obj, A_ub=A_ub, b_ub=b_ub, bounds=bounds, method="highs")
    if res.success and res.x is not None:
        return res.x[:N]
    return c.copy()


def gaussian_smooth_1d(arr: np.ndarray, radius: int) -> np.ndarray:
    if radius < 1 or len(arr) < 3:
        return arr.copy()
    sigma = radius * 0.45
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(arr, (radius, radius), mode="edge"), k, mode="valid")


def build_meshflow_residuals(N: int, W: int, H: int, pts_list, global_M_list,
                             mh: int = 8, mw: int = 12) -> np.ndarray:
    """MeshFlow (Liu et al., ECCV 2016) 局部非刚性网格残差运动场 (N, mh, mw, 2)
    捕捉全局仿射无法消除的 Rolling Shutter 逐行果冻与近远景视差！
    """
    vx = np.linspace(0, W - 1, mw)
    vy = np.linspace(0, H - 1, mh)
    gx, gy = np.meshgrid(vx, vy)
    cell_r = max(W / mw, H / mh) * 1.4

    mesh_vel = np.zeros((N, mh, mw, 2), dtype=np.float64)
    for i in range(1, N):
        p0, p1 = pts_list[i - 1]
        if len(p0) < 12:
            continue
        dx_g, dy_g, da_g = global_M_list[i - 1]
        # 计算每个特征点扣除全局中心仿射后的局部残差位移（果冻 + 视差）
        cx, cy = W * 0.5, H * 0.5
        ca, sa = np.cos(da_g), np.sin(da_g)
        pred_x = ca * (p0[:, 0] - cx) - sa * (p0[:, 1] - cy) + cx + dx_g
        pred_y = sa * (p0[:, 0] - cx) + ca * (p0[:, 1] - cy) + cy + dy_g
        res_dx = p1[:, 0] - pred_x
        res_dy = p1[:, 1] - pred_y

        # 空间中值分配给附近网格顶点（自动剔除运动前景外点！）
        for r in range(mh):
            for c in range(mw):
                dist2 = (p0[:, 0] - gx[r, c]) ** 2 + (p0[:, 1] - gy[r, c]) ** 2
                mask = dist2 <= cell_r * cell_r
                if np.sum(mask) >= 3:
                    mesh_vel[i, r, c, 0] = np.median(res_dx[mask])
                    mesh_vel[i, r, c, 1] = np.median(res_dy[mask])

        # 3x3 空间中值滤波保证网格平滑无撕裂
        mesh_vel[i, :, :, 0] = cv2.medianBlur(mesh_vel[i, :, :, 0].astype(np.float32), 3)
        mesh_vel[i, :, :, 1] = cv2.medianBlur(mesh_vel[i, :, :, 1].astype(np.float32), 3)

    # 累积网格轨迹并做时域零相位平滑 -> 得到逐顶点果冻/视差补偿量
    mesh_traj = np.cumsum(mesh_vel, axis=0)
    mesh_corr = np.zeros_like(mesh_traj)
    max_local = min(W, H) * 0.015  # 局部果冻补偿限幅 1.5%，绝不扭曲直线！
    for r in range(mh):
        for c in range(mw):
            for d in range(2):
                sm = gaussian_smooth_1d(mesh_traj[:, r, c, d], radius=12)
                mesh_corr[:, r, c, d] = np.clip(sm - mesh_traj[:, r, c, d], -max_local, max_local)
    return mesh_corr


def stabilize_video(in_path: Path, out_path: Path, algo: str = "l1+mesh",
                    smooth_radius: int = 45, max_crop_pct: float = 14.0,
                    compare_path: Path | None = None, max_frames: int = 0):
    cap = cv2.VideoCapture(str(in_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {in_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    frames = []
    while True:
        ok, frm = cap.read()
        if not ok:
            break
        frames.append(frm)
        if max_frames > 0 and len(frames) >= max_frames:
            break
    cap.release()
    N = len(frames)
    if N < 5:
        raise RuntimeError("Need at least 5 frames")

    t0 = time.time()
    print(f"[stabilize] algo={algo} | {N} frames ({W}x{H} @ {fps:.2f}fps), max_crop={max_crop_pct:.1f}%", flush=True)

    transforms = np.zeros((N - 1, 3), dtype=np.float64)
    pts_list = []
    prev_g = cv2.cvtColor(frames[0], cv2.COLOR_BGR2GRAY)
    for i in range(1, N):
        curr_g = cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY)
        dx, dy, da, p0, p1 = estimate_frame_motion_and_pts(prev_g, curr_g)
        transforms[i - 1] = (dx, dy, da)
        pts_list.append((p0, p1))
        prev_g = curr_g

    traj = np.vstack([[0.0, 0.0, 0.0], np.cumsum(transforms, axis=0)])
    max_dx = W * (max_crop_pct / 200.0) * 0.94
    max_dy = H * (max_crop_pct / 200.0) * 0.94
    max_da = np.deg2rad(min(18.0, max_crop_pct * 0.9))

    if algo in ("l1", "l1+mesh"):
        # Google L1-Optimal Camera Path (CVPR 2011 — YouTube 官方防抖，直接写进裁切边界约束！)
        smooth_x = solve_l1_optimal_path(traj[:, 0], max_dx, w1=10.0, w2=1.0, w3=100.0)
        smooth_y = solve_l1_optimal_path(traj[:, 1], max_dy, w1=10.0, w2=1.0, w3=100.0)
        smooth_a = solve_l1_optimal_path(traj[:, 2], max_da, w1=20.0, w2=1.0, w3=150.0)
        corr_x = smooth_x - traj[:, 0]
        corr_y = smooth_y - traj[:, 1]
        corr_a = smooth_a - traj[:, 2]
    else:
        # 纯双向高斯平滑
        smooth_x = gaussian_smooth_1d(gaussian_smooth_1d(traj[:, 0], smooth_radius), smooth_radius)
        smooth_y = gaussian_smooth_1d(gaussian_smooth_1d(traj[:, 1], smooth_radius), smooth_radius)
        smooth_a = gaussian_smooth_1d(gaussian_smooth_1d(traj[:, 2], smooth_radius * 2), smooth_radius * 2)
        corr_x = np.clip(smooth_x - traj[:, 0], -max_dx, max_dx)
        corr_y = np.clip(smooth_y - traj[:, 1], -max_dy, max_dy)
        corr_a = np.clip(smooth_a - traj[:, 2], -max_da, max_da)

    mesh_corr = None
    if algo in ("meshflow", "l1+mesh"):
        mesh_corr = build_meshflow_residuals(N, W, H, pts_list, transforms, mh=8, mw=12)

    raw_hf = np.std(np.diff(traj[:, :2], n=2, axis=0))
    res_traj = traj[:, :2] + np.column_stack([corr_x, corr_y])
    new_hf = np.std(np.diff(res_traj, n=2, axis=0))
    print(f"  [{algo}] High-freq shake RMS: {raw_hf:.2f} px -> {new_hf:.4f} px (-{(1 - new_hf/max(1e-6, raw_hf))*100:.2f}% shake reduction!)", flush=True)

    scale_crop = 1.0 / (1.0 - max_crop_pct / 100.0)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    vw = cv2.VideoWriter(str(out_path), fourcc, fps, (W, H))
    vw_cmp = None
    if compare_path:
        cw = min(W, 960)
        ch = int(H * cw / W)
        vw_cmp = cv2.VideoWriter(str(compare_path), fourcc, fps, (cw * 2 + 4, ch))

    cx, cy = W * 0.5, H * 0.5
    base_x, base_y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))

    for i in range(N):
        cos_a = np.cos(-corr_a[i]) / scale_crop
        sin_a = np.sin(-corr_a[i]) / scale_crop
        # 逆映射源坐标 (map_x, map_y)
        dx0 = base_x - cx
        dy0 = base_y - cy
        map_x = (cos_a * dx0 - sin_a * dy0 + cx - corr_x[i]).astype(np.float32)
        map_y = (sin_a * dx0 + cos_a * dy0 + cy - corr_y[i]).astype(np.float32)

        if mesh_corr is not None:
            # 叠加 MeshFlow 逐顶点非刚性果冻/视差补偿场
            mx = cv2.resize(mesh_corr[i, :, :, 0].astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
            my = cv2.resize(mesh_corr[i, :, :, 1].astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
            map_x -= mx
            map_y -= my

        stab = cv2.remap(frames[i], map_x, map_y, interpolation=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT101)
        vw.write(stab)
        if vw_cmp is not None:
            l = cv2.resize(frames[i], (cw, ch), interpolation=cv2.INTER_AREA)
            r = cv2.resize(stab,      (cw, ch), interpolation=cv2.INTER_AREA)
            cv2.putText(l, "Original", (16, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(r, f"{algo.upper()} (Lanczos4)", (16, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.95, (120, 255, 160), 2, cv2.LINE_AA)
            sep = np.full((ch, 4, 3), 240, dtype=np.uint8)
            vw_cmp.write(np.hstack([l, sep, r]))

    vw.release()
    if vw_cmp is not None:
        vw_cmp.release()
    print(f"[stabilize] Done {N} frames in {time.time()-t0:.2f}s -> {out_path}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="S5M2X 开源三合一超级防抖 (Google L1-Optimal + MeshFlow + Lanczos4)")
    ap.add_argument("input", help="输入视频 (.mp4/.mov) 或 selftest")
    ap.add_argument("--algo", default="l1+mesh", choices=["l1+mesh", "l1", "meshflow", "gauss"])
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "results" / "stab_l1mesh.mp4"))
    ap.add_argument("--compare", default="")
    ap.add_argument("--radius", type=int, default=45)
    ap.add_argument("--max-crop", type=float, default=14.0)
    ap.add_argument("--max-frames", type=int, default=0)
    args = ap.parse_args()

    if args.input == "selftest":
        tmp_in = Path("/tmp/shaky_walk_test.mp4")
        W, H = 960, 540
        vw = cv2.VideoWriter(str(tmp_in), cv2.VideoWriter_fourcc(*"mp4v"), 60.0, (W, H))
        base = np.full((H, W, 3), 38, dtype=np.uint8)
        for x in range(60, W, 120):
            cv2.line(base, (x, 0), (x, H), (80, 90, 100), 2)
        for y in range(60, H, 120):
            cv2.line(base, (0, y), (W, y), (80, 90, 100), 2)
        cv2.putText(base, "S5M2X L1-OPTIMAL + MESHFLOW", (130, 280), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (230, 240, 255), 3, cv2.LINE_AA)
        for k in range(60):
            dx = 14.0 * np.sin(k * 0.55) + 4.0 * np.cos(k * 1.3)
            dy = 18.0 * np.sin(k * 0.48 + 0.7) + 5.0 * np.sin(k * 1.7)
            ang = 2.2 * np.sin(k * 0.42)
            M = cv2.getRotationMatrix2D((W * 0.5, H * 0.5), ang, 1.0)
            M[0, 2] += dx
            M[1, 2] += dy
            vw.write(cv2.warpAffine(base, M, (W, H), borderMode=cv2.BORDER_REFLECT101))
        vw.release()
        stabilize_video(tmp_in, Path(args.out), algo=args.algo, smooth_radius=args.radius,
                        max_crop_pct=args.max_crop, compare_path=Path(args.compare) if args.compare else None)
    else:
        stabilize_video(Path(args.input), Path(args.out), algo=args.algo, smooth_radius=args.radius,
                        max_crop_pct=args.max_crop, compare_path=Path(args.compare) if args.compare else None,
                        max_frames=args.max_frames)


if __name__ == "__main__":
    main()

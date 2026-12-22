# Google Camera 计算摄影栈（S5M2X）

本目录集中存放面向 **Panasonic LUMIX DC-S5M2X** 的全部 Google Camera 计算摄影算法、机内双槽菜单/OSD 补丁与实拍验证产物。

## 目录结构

```
谷歌相机算法/
├── hdrplus_full/          # C99/NEON 核心引擎（Google HDR+ / Night Sight 15帧 / Super Res Zoom 2x / Pixel 5+ 包围 / LiveComposite 0x4DF4D0 1:1 借壳核）
│   ├── align.c            # Stage 1: int16x8_t NEON 4层金字塔 + 亚像素位移场 + EV 包围归一化
│   ├── merge.c            # Stage 2: 双实数打包 2D FFT + 双Tile IFFT + 16行 L2循环条带 + 软膝高光恢复
│   ├── finish.c           # Finishing: Malvar 5x5 + 保边净彩 + Mertens 7层 LTM + 纯亮度 Y 三层 USM
│   ├── superres.c         # Google Super Res Zoom (Wronski 2019): 2x2 结构张量核 + 双带宽 G/RB + Post-LTM 净彩
│   ├── livecomp_hook.c    # S5M2X 0x4DF4D0 1:1 借壳流式核（stride=0x3200，AtBlendComplete 回调）
│   ├── io_dng_lut.c       # 16-bit 线性 DNG 1.4 / PPM / 17^3 .cube 导出
│   ├── auto_hdr_batch.py  # 一键 EXIF 连拍自动分组 & 批量出片工具
│   ├── hdrplus_full       # Mac 原生编译产物
│   └── hdrplus_full_a64   # S5M2X 静态 aarch64-linux-musl 编译产物
├── google_hdr_patch/      # 机内「只增不改」双槽菜单 (GHDR Fast / GHDR Full) + 免持稳 OSD 提示补丁
│   ├── build_google_hdr_assets.py
│   ├── google_hdr_menu_patch.py  # 59 项只增不改补丁（保留原厂全部 20 槽）
│   └── sim_verify_ui.py          # 本地 S5M2X Camera-UI 模拟器实屏验证
└── results/               # 24MP 真机对比图、DNG、ISP 曲线表与可直拷 SD 卡的 Google .cube LUT
    ├── s5m2x_google_look.cube
    ├── real_burst_107/
    └── isp_tables/
```

## 常用命令

以下命令在仓库根目录执行；需要用户自备合法解包的固件 / 本地模拟器，可用环境变量
`LUMIX_ROOT`、`EMU_ROOT` 指定路径：

```bash
# 1. 重编 Mac + S5M2X aarch64 引擎（零警告）
cd 谷歌相机算法/hdrplus_full && make clean && make && make aarch64

# 2. 自动分拣并批量处理真机 .RW2 连拍目录
python3 谷歌相机算法/hdrplus_full/auto_hdr_batch.py <DCIM目录> --dry-run

# 3. 校验 59 项「只增不改」双槽菜单与免持稳 OSD 补丁
LUMIX_ROOT=<包含 work/compress_pr_app.bin 的本地工作区> \
  python3 谷歌相机算法/google_hdr_patch/google_hdr_menu_patch.py plan
```

> 详细字节级地址与整合实施总手册见
> [852 · 全栈计算摄影与超级防抖整合实施总手册](../杂项/docs/852-S5M2X全栈影像与超级防抖整合实施总手册-20261222.md)。

> ⚠ **TDL 冲突提示**：本目录 `google_hdr_patch` 的 Google HDR 17³ TDL 与 `防抖算法/` 的电影高光滚落 TDL 使用**同一组 3 个 TDL 平面**（`0x41E9018F0/0x41E9065B4/0x41E90B278`，58,956 B），同一份 `compress_pr_app.bin` **只能二选一**，不能同时写入。详见 [852 总手册 §122.6](../杂项/docs/852-S5M2X全栈影像与超级防抖整合实施总手册-20261222.md)。

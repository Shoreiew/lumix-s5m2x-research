# S5M2X 内建 ARRI LogC3（S1M2E 原生 1:1）· 复现包

2026-12-17 · 适用：**LUMIX DC-S5M2X V2.7** · RAM-only · 回滚 = 断电/重启

本目录提供把 **S1M2E 原生 ARRI LogC3** 搬进 S5M2X Photo Style 的完整可复现资料：
改哪些地址、改成什么值、怎么校验、怎么回滚。

> 完整“为什么/是什么/证据链”见 667 改造教程、
> 665 原生实现对照、
> 666 可上机包。

## 30 秒版本：需要改什么

| # | 位置（PA） | 原值 → 新值 | 说明 |
|---|---|---|---|
| 1 | `0x41CB45400/408`、`0x41F01E098`、`0x4239F4C98`（西语；英语 `0x423A11688`）、T1/T2 表 flags | 见 667 §4 / `apply_camera.py` Stage A | 复制隐藏 `code12=Like2100(HLG)` 槽为可见第 20 项 `ARRI LogC3`，共 20 条写 |
| 2 | **set54** `rec27`=`0x41E744790`、`rec28`=`0x41E744860`（各 208 B） | → **variantC**（官方 rec89 X/Y，Y+95） | ARRI 高亮真正读取的 gamma；**不要改** rec0/1/103/104 |
| 3 | **TDL id9** `0x41E9018F0`（58,956 B 三平面 + 4 B 对齐） | → **S1M2E 原生 LogC3 17³ 表** | `3d8d19f5…`；块号 65545 |
| 4 | compact10 **record10** `0x41E74C168`（0x424 B） | CC0/CC2（42 个 s16）→ S1M2E LogC3 值 | 其它字段保留；`a46b8c50…` |
| 5 | `0x41609372C`（`+0xE0C`） | 在 ARRI 高亮时写 **`0x0C`** 再按 SET | 1 字节；不写 SET 仍 STD；其余字段 `(E1A,E17,E4FF)` 应为 `10,0c,00` |

**不要碰**：NAND、mtd、loader1、program#0、compress_pr、内核；也不要改 rec0/rec1/rec103/rec104。

## 快速开始（在仓库根目录）

```bash
cd arrilogc3/s1m2e_1to1
python3 prepare_data.py                 # 从 data/*.csv 重建 5 个 .bin 并校验 SHA-256
python3 apply_camera.py --probe         # 只读预检，必须 PROBE OK
python3 apply_camera.py --apply-ui      # Stage A: UI 20 项
python3 apply_camera.py --apply-data    # Stage B: rec27/28 + CC10 + TDL（约 2–5 min）
python3 apply_camera.py --arm-select    # 另开终端；听它说写了 E0C 后，在相机按 SET
```

相机操作见 runbook.md。先确认是 **USB-C 控制台 04da:2380**（`/dev/cu.usbmodem*`），
不是服务模式 `04da:2370`。

## 文件

| 文件 | 内容 |
|---|---|
| `apply_camera.py` | probe / Stage A / Stage B / arm-select / verify；serial 真机 + tcp(QEMU) |
| `prepare_data.py` | 从下列 CSV 重建 `.bin`，逐个 SHA-256 校验 |
| `data/rec27_28_variantC.csv` | 49 个 X/Y 节点（X=官方 rec89；Y=官方值+95，95..877） |
| `data/cc_record10_logc3.csv` | 1060 B record10 全量字节（只有 CC0/CC2 与 record10 原厂不同） |
| `data/tdl_id9_native_logc3.csv` | 4913 节点 × 3 平面（21-bit 单位）的 S1M2E 原生 3D LUT |
| `manifest.json` | 目标 PA/长度/SHA-256 |
| `runbook.md` | 真机操作 runbook、预检/读回判据、回滚 |

`.bin` 不直接入库（沿用仓库“不发布二进制固件片段”的口径）；运行 `prepare_data.py` 即可按 CSV 重建并校验。

## 真机状态（2026-12-17）

- 首次完整执行：`--probe` OK → Stage A PASS → Stage B PASS（rec27/28 全哈希、CC10 全哈希、TDL 7/7 对齐采样）→ E0C 写入 → SET。
- state：`E0C=0x0c, E1A=0x10, E17=0x0c, E4FF=0x00`。
- 同曝光（ISO400、1/250、f/1.8）Standard→ARRI：暗部大幅抬起、相对反差降低（2.05→0.64）、色度下降（8.9→4.8）、无 255 裁剪 → 符合 LogC3 log 响应。
- **已知边界**：Photo Style 图标仍显示旧槽的 **HLG 2100**（37复核 PS-0060 已知）；无 S1M2E 实拍参照，所以不能宣称“成品像素 1:1 已实测”。

> 只写 RAM；回滚=断电重启。禁止 NAND/刷机。

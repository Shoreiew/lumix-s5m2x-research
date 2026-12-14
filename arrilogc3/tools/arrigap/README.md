# arrigap —— 176 号报告的产物

正式报告：`analysis\176-外部LUT与原生ARRI差异分析.md`

## 一句话

把 **S5M2X 的 V-Log / V-Gamut** 变成 **ARRI LogC3 / AWG3**，或者变成 **ARRI 709 观感**。
数学上来自 ARRI EI800 LogC3 公式 + AWG3 原色 + ARRI Look Library Film-A；全部离线生成，未碰相机。

## 文件怎么选

### 1. 想要“真正的 LogC3 素材”（推荐）

**后期（画质最好）：**
- Resolve 里用 `VLog_to_LogC3_AWG3.dctl`，放在第一个节点。
- 输入：V-Log 10-bit；默认 full range。如果素材是 64–940，把 `INPUT_VIDEO_RANGE` 改成 1，`OUTPUT_VIDEO_RANGE` 也按需要改。
- 输出：LogC3/AWG3。下一节点用 ARRI LogC3 输入 + AWG3，或直接套 ARRI 709 LUT。

**机内（零风险，直接录 LogC3 近似）：**
- `VLog_to_LogC3_AWG3_full_17.cube`（full range）或 `VLog_to_LogC3_AWG3_video_17.cube`（video range）。
- 相机：Photo Style → REAL TIME LUT → 载入；基础风格必须是 V-Log。
- 与原生 S1M2 LogC3 的差：约 **1 码 / dE00 0.36 均值、2.84 最大**（17³）；正常颜色几乎一样。

### 2. 想要“ARRI 观感”直出

- 机内：`VLog_to_ARRI709_FilmA_17.cube`（17³，相机实际网格）。
- 后期：`VLog_to_ARRI709_FilmA_33.cube`（33³，Resolve 里用，质量更好）。
- 输入 full-range V-Log，输出 Rec.709 显示。**这是 look，不是 log，后期空间会少。**

### 3. 不要做的事

- 不要把 ARRI 的 **LogC3→Rec709** LUT 直接套在 V-Log 上：dE00 均值 5.4、最大 21.7，输出码差 109 码均值。
- 不要只注入 gamma 就以为得到 LogC3：文件会几乎等于 V-Log；按 LogC3 解码暗部抬 +1.65 档。

## 上机校准（第一次用必做）

1. 拍 18% 灰卡，V-Log 基座 + LUT。
2. 正确结果：LogC3 **400（full）** 或 **407（video）**；黑 **95/145**。
3. 如果整体差一个常数：换 full/video 版本的 `.cube`，或改 DCTL 的 `INPUT_VIDEO_RANGE`/`OUTPUT_VIDEO_RANGE`。
4. 如果暗部抬、亮部压：黑位没对齐（33 码问题），不要把它当 LogC3，回到后期 DCTL。
5. 拍 Macbeth/饱和色卡，和 ARRI 官方 LUT 输出比；饱和色偏说明色域转换没生效。

## 文件清单

| 文件 | 说明 |
|---|---|
| `VLog_to_LogC3_AWG3_full_33.cube` | 33³，V-Log/V-Gamut → LogC3/AWG3，full range，后期/Resolve |
| `VLog_to_LogC3_AWG3_full_17.cube` | 17³，full range，机内 |
| `VLog_to_LogC3_AWG3_video_17.cube` | 17³，video range 64–940，机内 |
| `VLog_to_ARRI709_FilmA_17.cube` | 17³，V-Log → ARRI 709（Film-A），机内直出 |
| `VLog_to_ARRI709_FilmA_33.cube` | 33³，V-Log → ARRI 709（Film-A），后期 |
| `VLog_to_LogC3_AWG3.dctl` | Resolve DCTL，纯数学 |
| `native_vs_external.csv` | 原生 / V-Log / 注入 / 17³ LUT 逐档码值 |
| `stage1_curves.py` / `.json` | 曲线拟合、码值分配、裁切档数 |
| `stage2_colour.py` / `.json` | 色域误差、CC2 log 域误差、dE |
| `stage3b_lut.py` / `.json` | Rec.709 look LUT 仿真（17³/33³） |
| `stage4_roundtrip.py` / `.json` | 10-bit 往返、Film-A 色调压缩 |
| `stage5_loglut.py` / `.json` | log-to-log LUT 仿真（17³/33³） |
| `arri_core.py` / `lutlib.py` | 数学函数 |
| `arri_look/` | ARRI 官方 87 个 Look Library LUT（33³） |
| `arri_look.zip` | 原始下载包（34 MB） |

## 关键数字（与原生 S1M2 ARRI LogC3 off 比）

| 路径 | 码值 | dE00 |
|---|---:|---:|
| 后期 DCTL（float） | 0.4–0.5 码中性灰；1.4–1.9 码 10-bit 往返 | 0.22 |
| 机内 17³ log-to-log | 1.03 码均值 | 0.36 均值 / 2.84 最大 |
| 33³ log-to-log | 0.43 码 | 0.19 / 1.06 |
| 只换 gamma 不换色域 | — | 2.9 均值 / 7.3 最大（Macbeth）；极端饱和 21.6 |
| 只注入 gamma | 文件 ≈ V-Log（−2…+8.5 码） | — |

## 复现

```
.venv/Scripts/python.exe stage1_curves.py
.venv/Scripts/python.exe stage2_colour.py
.venv/Scripts/python.exe stage3b_lut.py
.venv/Scripts/python.exe stage4_roundtrip.py
.venv/Scripts/python.exe stage5_loglut.py
.venv/Scripts/python.exe make_products.py
```

需要 `numpy`。`arri_look.zip` 从 ARRI 官网下载（34 MB，87 个 33³ `.cube`）。

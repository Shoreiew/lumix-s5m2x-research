# 原生 ARRI LogC3 研究（S5M2X / S1M2E）

> 2026-12-14 提升为仓库一级目录（原 `projects/arrilogc3/`），并把工作区里同项目的报告、安装指南、
> Gamma 记录抽取、LUT 工具与模拟器配置一并归入本目录。

本目录记录 **“S5M2X 固件原生 ARRI LogC3”** 从可行性 → 曲线标定 → 440 行结构 → S1M2E 参数对齐 →
机内 LUT / 原生录制链 → S1M2E 整机模拟器 → S5M2X 机内 ARRI 栏目的完整研究过程，含 591–667 号报告、
对齐脚本与 `paired/` 计划（2026-12-15 增补 636–664；**2026-12-17 增补 665–667 与 `s1m2e_1to1/`**）。

## 目录

| 路径 | 内容 |
|---|---|
| `164-ARRI-LogC3移植可行性.md` | 最早可行性分析（S1M2 原生 LogC3 移植到 S5M2X 的墙与路径） |
| `176-外部LUT与原生ARRI差异分析.md` | 外部 LUT 能复刻数学、复刻不了原生 DR Boost/监看链路 |
| `543-ARRI-LogC3原生曲线与标定-20261210.md` | 曲线记录抽取与 ARRI 公式标定 |
| `544-S5M2X固件原生ARRI-结构与补丁设计-20261211.md` | 固件结构（gamma set / 记录槽 / TDL）与补丁设计 |
| `591–636-*.md` | 项目主报告：审计、曲线钉死、S1M2E 逆向、443 对齐、S1M2E 整机模拟器 632–636 |
| `636–664-*.md` | **2026-12-15**：S1M2E 整机打通（init/finit、PSM、首屏、P0 告警闭环 636–656）、
  S1M2E 原生 LogC3 像素级 1:1（657–659）、S5M2X 机内 ARRI LogC3 栏目（RAM 注入 660–664） |
| `665–667-*.md` | **2026-12-17 新增**：665 原生实现对照与数据缺口；666 S1M2E 原生 1:1 可上机包 + 真机执行/首拍；**667 改造教程（告诉别人怎么改）** |
| `s1m2e_1to1/` | **2026-12-17 新增可复现包**：`apply_camera.py`（probe / Stage A / Stage B / E0C 选择）、`prepare_data.py`、`data/*.csv`（gamma/CC/TDL 文本源）、`manifest.json`、`runbook.md` |
| `paired/` | 609–664 的对齐计划/脚本/数据（DCTL、CSV、Python；新增 native659 / pixel658） |
| `images/` | ARRI 栏目 RAM 注入截图（`arri_logc3_ram_col_20261215.png`） |
| `ARRILogC3-安装学习指南.md` | 三条安装路线（LUT / 运行期记录 / 永久改 compress_pr）与风险 |
| `arrilog-extract/` | S1M2 两条 208 B LogC3 Gamma 记录的来源、SHA-256 与 49 节点 CSV |
| `tools/arrilogport/` | 记录扫描、曲线拟合、patch 生成的脚本与台账 |
| `tools/post_lut/` | V-Log → ARRI709 / LogC3 AWG3 的 LUT 生成脚本 |
| `tools/arrigap/` | ARRI 色彩链路实验脚本、DCTL、native DCTL/CSV、emu_probe |
| `emu/` | 模拟器 ARRI patch 配置、恢复文本、内存对照 |

## 阅读顺序

1. **想先看懂“三条安装路线”** → `ARRILogC3-安装学习指南.md`
2. **想看曲线本身** → `arrilog-extract/README.md` + `543`
3. **想理解固件结构** → `544` → `591/592` → `607`（最终成果总报告）
4. **想做 1:1 对齐** → `608–631`（S1M2E 双表与 443 对齐），`paired/` 是执行级脚本
5. **想看整机/模拟器** → `632–656`（S1M2E 整机模拟器、首屏与 P0 告警闭环）
6. **想看像素级 1:1 与机内栏目** → `657–664`（双表反演、机内 ARRI 栏目 RAM 注入）
7. **想自己生成 LUT** → `tools/post_lut/` + `tools/arrigap/`
8. **想自己把 ARRI LogC3 装到 S5M2X / 看改哪些地址** → **`667-*.md` + `s1m2e_1to1/`**（2026-12-17；含真机验证、回滚与边界）

## 未上传（本地）

大体积 LUT 与第三方材料不入库，见 `PUBLISH-NOTES.md`：`work/arrilog/`（官方 ARRI LUT 包、
官方 Look Library、生成的 `.cube`）、`work/arrigap/`（大 `.cube`、`arri_look.zip`、内存切片 dump）、
`额外学习文档/arrilog-extract/*.bin`（两条 208 B 固件记录本体）等。

> 2026-12-17：`s1m2e_1to1/` 的 `.bin` 未直接入库（沿用“不发布二进制固件片段”口径），
> 由 `data/*.csv` 经 `prepare_data.py` 重建并逐个 SHA-256 校验；真机首拍原片不入库（本地 `work/realcam/`）。

> 所有内容为**自有设备 + 离线静态/模拟器**研究；不碰他人设备。

# 公开仓库副本说明（2026-12-17 更新）

本目录是工作区 **ARRI LogC3 项目**的公开副本（208 文件 / 约 2.1 MB），来源与归并范围：

- 工作区 `arrilogc3/`（591–636 报告、`paired/`、脚本）——原 `projects/arrilogc3/`
- 工作区 `arrilogc3/` 新增 **636–664** 报告与 `paired/native659*`、`paired/pixel658*`（2026-12-15）
- 工作区 `work/emus5m2x/shots/arri_logc3_ram_col_20261215.png` → `images/`
- 工作区 `analysis/`：`164`、`176`、`543`、`544` 四份 ARRI 报告
- 工作区 `额外学习文档/ARRILogC3-安装学习指南.md` 与 `arrilog-extract/`（README、49 节点 CSV）
- 工作区 `work/arrilogport/`、`work/arrilog/post_lut/`、`work/arrigap/` 的**脚本/DCTL/台账**
- 工作区 `work/emus5m2x/patch_arri.json`、`work/emumax/{patch,restore}_arri.txt`、`work/s5m2xval/arri_mem.hex`
- **2026-12-17 新增**：`665–667` 报告、`s1m2e_1to1/`（`apply_camera.py`、`prepare_data.py`、`data/*.csv`、`manifest.json`、`runbook.md`）；同步 661/663/664 与 `paired/README.md` 的 12-16 复核更正

## 合规处理

- 文本类文件已脱敏：本机盘符路径（Windows 盘符 + `lumix` 前缀）、服务器家目录、构建机用户名、外部来源标识。
- **未发布**（体积或合规原因）：
  | 内容 | 原因 |
  |---|---|
  | `arrilog-extract/LogC3-EI800-*.bin`（2 × 208 B） | 从 S1M2 固件切出的记录本体；节点值已由 `LogC3-EI800-gamma-knots.csv` 与 README 完整披露 |
  | `work/arrilog/official/ARRI-LogC3-LUT-Package.zip`（47 MB）及 ARRI 官方 PDF | 第三方官方材料，原样不转载 |
  | `work/arrigap/arri_look/`、`arri_look.zip`（32 MB） | ARRI 官方 Look Library（第三方） |
  | `work/arrilog/post_lut/*.cube`、`work/arrigap/**/*.cube`、`work/arrilog/camera_s5m2/ARRI709.cube` | 生成的大体积 LUT（本地保留；生成脚本已入库） |
  | `arrilogport/patch/*.bin`、`arrigap/fw_native/*.bin`、`emu_probe/slices/*.bin` | patch 记录/内存切片二进制，按“不发布 .bin”口径留本地 |
  | `s1m2e_1to1/*.bin`（rec27/28 2×208 B、CC10 1060 B、TDL 58,956 B） | 沿用 `不发布 .bin` 口径；由 `data/*.csv` + `prepare_data.py` 逐字节重建并校验 SHA-256 |
| 真机首拍原片 `work/realcam/20261217_s1m2e_pixel/`（4 轮 JPG+RW2） | 个人场景照，未入公开仓库；统计结论写在 666 / 667 |
| 固件本体、UPD、`compress_pr` 等组件 | 红线：固件本体不上传 |

> 需要 LUT 或 `.bin` 时，请在本地工作区 `work/arrilog/`、`work/arrigap/` 取用。

# 公开仓库副本说明（2026-12-15）

本目录是工作区 `work/af-native-s5x27/` 的公开副本：**机内原生追焦 N1 / N1-O / N1-B 原生试验与选槽复核**，
配套报告 `docs/799`、`docs/801`、`docs/805`、`docs/806`、`docs/821`–`docs/824`。

## 内容

- `SLOTS-OFFLINE.md`、`CHANGE.md`：改动前清单与各轮结论
- `point.S` / `point_b.S`：原生模块 ASM 补丁源码；`build.py` / `build_rampatch.py`：构建脚本
- `model_box.py`、`test_*.py`、`*.json`：主体框模型、四版本差分、选槽复核与动态回放数据

## 未发布（留本地）

- `out/`、`out-n1o/`、`out-n1b/` 下的 `06_compress_pr.*.emu.bin`（各 ~16 MB，已打补丁的固件组件）、`point.elf`、`point.o`、`point.bin`：属固件派生二进制与构建产物，不上传。

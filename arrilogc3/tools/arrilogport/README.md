# arrilogport —— 164 号报告的产物

正式报告：`analysis\164-ARRI-LogC3移植可行性.md`

## 结论摘要

- S1M2 ARRI LogC3 的 208 B 记录与 S5M2X V-Log 记录**同格式**（12 B 头 + 49×u16 X + 49×u16 Y，小端），
  头前 8 字节逐字节相同（`31 0E 0A 00 00 00 00 00`）。
- 但 V-Log 在固件里有 **9 份副本（记录 109–117）**，视频实测走 **gamma set 65 = 记录 k8（117）**，
  只改 set 26 的 k0（109）无效。
- 只换 gamma 得不到 ARRI 观感：色域仍是 V-Gamut、黑位仍按松下、没有 ARRI 709 LUT。
- 换与不换的影调差：DR-Boost-off 版同 X 只差 **−3.5…+11 码**（≤0.15 档）；on 版整体 +0.66 档。

## 文件

| 文件 | 说明 |
|---|---|
| `patch/block_after_0x1D12A30.bin` | **推荐补丁**：9 条 V-Log 记录（1872 B），保留各自 12 B 头，只换 196 B 的 X/Y |
| `patch/block_before_0x1D12A30.bin` | 原始 9 条块，改前校验用 |
| `patch/vlog_record_arrilog_off.bin` / `_on.bin` | 单条 208 B（保留我们的头） |
| `patch/vlog_record_fullcopy_arri_off.bin` | 整条原样复制（含 ARRI 头，仅作对照） |
| `patch/gmal_x_0x16302400.bin` / `gmal_y_0x16302480.bin` | 路线 2b：直接写 GMAL X/Y 寄存器的 98 B 镜像 |
| `curves_side_by_side.csv` | 三条曲线逐节点并列 + Δ |
| `byte_diff_evidence.txt` | 208 B 逐字节差异 |
| `summary.json` | 地址 / 哈希 / 结构摘要 |
| `records_scan.json` | 126 条记录扫描（头、Ymax、去重） |

## 复现

```
python compare_records.py    # 三条记录逐字节/逐节点对比
python curve_fit.py          # 对 LogC3 / V-Log 公式拟合，得黑位与输入比例
python parse_gset2.py        # 重建 gamma set 表（95 项 × 0x48）
python make_artifacts.py     # 生成曲线 CSV、色域误差、补丁镜像
python make_patch.py         # 生成 9 条块补丁与哈希
```

（本机需要带 numpy/capstone 的 Python；DSH 自带运行时路径见报告 164 附录。）

## 关键地址

```
记录数组        文件 0x1D0D1A0   VA 0x1_1E7431A0   PA 0x4_1E7431A0  (126 × 0xD0)
V-Log k0        文件 0x1D12A30   VA 0x1_1E748A30   PA 0x4_1E748A30
V-Log k8        文件 0x1D130B0   VA 0x1_1E7490B0   PA 0x4_1E7490B0
9 条块          文件 0x1D12A30..0x1D1317F (0x750 B)
gamma set 表    文件 0x1D0B618   (95 × 0x48)；set 26 -> 记录 109，set 65 -> 记录 117
GMAL X / Y      MMIO 0x16302400 / 0x16302480（各 98 B，32 位可寻址）
```

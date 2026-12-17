# 数据表（文本源）

| 文件 | 行/列 | 用途 |
|---|---|---|
| `rec27_28_variantC.csv` | 49 行：`i,x,y` | set54 rec27/rec28 的 gamma（官方 rec89 X/Y，Y+95） |
| `cc_record10_logc3.csv` | 1060 行：`offset,byte` | compact10 record10 全量 1060 B（CC0/CC2 为 S1M2E LogC3 值） |
| `tdl_id9_native_logc3.csv` | 4913 行：`node,p0,p1,p2` | S1M2E 原生 LogC3 3D LUT（三平面、21-bit） |

运行 `../prepare_data.py` 即可重建 `.bin` 并校验 `../manifest.json` 的 SHA-256。`.bin` 不入库。

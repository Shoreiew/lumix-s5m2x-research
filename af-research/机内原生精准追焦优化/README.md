# 机内原生精准追焦优化专题（`af-research/机内原生精准追焦优化/`）

> **对象**：Panasonic LUMIX DC-S5M2X（MC8223X）V2.7（`compress_pr_app.bin`，Cortex-A53）
> **状态**：4 模块核心精准对焦栈（660 B）已完成 **Unicorn 真指令回归 + 本地 x27 整机首启（`diff_px=0`）+ 真机 `04DA:2370` EL3 v4 纯 DRAM 7/7 回读实证**；P0（60p 全速 60Hz PDAF + S1R2 V1.3 AF-C）、`TailZero`、`B3v2`、`ROI2x` 已完成 Unicorn 验证与离线打包。
> **合规**：本目录仅包含开源 ARM64 汇编源码（`.S`）、离线构建/验证脚本（`.py`）、元数据清单与 Markdown 报告；**不含原厂固件二进制、不含 `.bin` 产物、不含密钥/口令/序列号**。

---

## 与 `1080p-full-60p-pdaf/` 的明确区分

两个专题**互为上下游、职责完全独立**，请勿混淆：

| 维度 | [`../../1080p-full-60p-pdaf/`](../../1080p-full-60p-pdaf/README.md)（硬件读出模式专题） | **本目录 `机内原生精准追焦优化/`（机内原生追焦算法优化专题）** |
|---|---|---|
| **解决的问题** | 1080p 全画幅 60p 原厂走 `h=2` 水平合并把相位像素加没了 → 改为 **`h1v3`** 从传感器端恢复真 PDAF | 解决全模式（含照片/24p/30p/60p）下的**对焦精度、防丢锁、防抖、频控与 AI 识别分辨率** |
| **改动层级** | 传感器读出模式表（SDM / TG / VdOut / 44B 请求 / eSM） | AF 选格（`0x391E30`）→ 历史判分（`0x395538`）→ 下游选槽（`0x3211D4`）→ PDAF 光圈/频控门（`0x3745A8`/`0x38975C`）→ AI 裁剪与发布（`0x75983C`/`0x6FFC50`） |
| **能否叠加** | 独立生效（提供硬件相位像素） | **可与 `h1v3` 60p PDAF 无冲突叠加**（其中 P0 的 `PDAF-60Hz` 在开启 `h1v3` 60p 后可直接把录像相位闭环从 30 Hz 翻倍到 60 Hz） |

---

## 收录内容

### 报告
- **[853-机内原生精准追焦全栈优化与真机验证总报告-20261222.md](853-机内原生精准追焦全栈优化与真机验证总报告-20261222.md)** — 总报告：下游消费者与 `X4` 闭合、4 模块真机 DRAM 实证（660 B）、P0/TailZero/B3v2/ROI2x 扩展栈、S1R2 `59_hm_d_reid.bin` 与同构模型比对、复测清单。
- **[826-AF移动框历史判分与选槽回归-20261216.md](826-AF移动框历史判分与选槽回归-20261216.md)** — 移动主体框下旧方案 N1-B 的延迟清分反例，以及 §7 的最新闭合结论。
- **[manifest-precision.json](manifest-precision.json)** — 四模块精准对焦栈（660 B）的偏移、字节数与 SHA-256 清单。

### ARM64 汇编源码（`src/`）
| 文件 | 切口 / 空洞 | 体积 | 作用 |
|---|---|---:|---|
| [src/cell_hyst.S](src/cell_hyst.S) | `0x393BB8` / `0x1E60` | 112 B | `0x391E30` 选格质心 ±0.15 格迟滞（消除 ±96/±120 单位跳格） |
| [src/mov_lock.S](src/mov_lock.S) | `0x395538` / `0x1B78` | 260 B | 消除移动窄主体因 3 帧历史滞后触发的原厂误清分卡槽 |
| [src/slot_hyst.S](src/slot_hyst.S) | `0x3211D4` / `0x1D20` | 284 B | `0x321090` 槽边界 ±8 迟滞（消除每两帧翻槽抽搐） |
| [src/tail_zero.S](src/tail_zero.S) | `0x6FFD2C` / `0x2520` | 64 B | `0x6FFC50` 发布 `0x204` 前清零 `count..39` 尾部残留幽灵框 |
| [src/roi2x.S](src/roi2x.S) | `0x75983C` & `0x6FFCDC` / `0x2300` | 484 B | CE 硬件动态 2× 局部裁剪 + 坐标反算（0 重训获 2× 等效识别分辨率） |
| [src/point_or.S](src/point_or.S) | `0x395350` / `0x1B78` | 320 B | 输出隔离折返门控 `1:2:1` FIR 基准对照原型 |

### 构建与离线验证脚本（`scripts/`）
- [scripts/build.py](scripts/build.py) / [scripts/build_rampatch.py](scripts/build_rampatch.py) — Cortex-A53 编译、静态安全断言、LZ4 回环与 EL3 v4 `rampatch` 离线打包脚本（需用户本地自备合法解包固件）。
- [scripts/test_precision.py](scripts/test_precision.py) / [scripts/test_mov_lock.py](scripts/test_mov_lock.py) / [scripts/test_opt.py](scripts/test_opt.py) / [scripts/test_p0_p1.py](scripts/test_p0_p1.py) / [scripts/test_tail_zero.py](scripts/test_tail_zero.py) / [scripts/test_roi2x.py](scripts/test_roi2x.py) / [scripts/test_x27_local.py](scripts/test_x27_local.py) — 全套 Unicorn 与本地 x27 模拟器验证脚本。

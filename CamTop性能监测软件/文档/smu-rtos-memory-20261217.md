# SMU / RTOS 内存占用实时快照（2026-12-17 23:29–23:32）

> 相机在线（/dev/cu.usbmodem1102）；只读 `/dev/exmem` 通过 readmem.elf 读取 SMU 表 + TCB 池，不读 buffer 内容，不写相机。
> 数据：`SMU_FLAG` @ PA 0x4172A6C20（4000 B）+ `SMU_USED` @ PA 0x411E4C020（648000 B）；TCB 池 PA 0x417D7D000（43 页）。
> 夹具：`smu-fixture/flags_20261217.bin` / `used_20261217.bin`；逐槽表：[smu-live-20261217-2330.csv](smu-live-20261217-2330.csv)。

## 1. SMU 内存（实时）

| 指标 | 当前值 |
|---|---:|
| 在用槽 | **122 / 1000（12.2%）** |
| SMU 已用 | **1,879,554,176 B = 1792.48 MiB = 1.750 GiB** |
| SMU 池容量（固件常量 7471） | **7471 MiB = 7.295 GiB** |
| 已用比例 | **23.99%** |
| 非安全窗口（PA < 0x4_80000000） | 1295.48 MiB（117 槽） |
| 安全窗口（PA ≥ 0x4_80000000） | 497.00 MiB（5 槽：RAW_RCM 2×100 MiB + YC 3×99 MiB） |
| 账本空闲 | 5678.52 MiB（7471−1792.48）；扣固定 video 180 / IPC 0.75 / audio 1.5 MiB 后 ≈ 5496.25 MiB |
| PA 范围 | 0x4_2D0E0000 – 0x5_F95C4000（最大预算；不读这些 buffer） |

**按 attr 分布（实时）**

| attr | 名称 | 槽数 | MiB |
|---:|---|---:|---:|
| 3 | NORMAL_MONYC | 7 | 584.8 |
| 6 | NORMAL_IMGMAIN | 10 | 425.0 |
| 145 | YC | 3 | 297.0 |
| 34 | RAW_RCM | 2 | 200.0 |
| 129 | LIMITED1G_YC | 6 | 108.0 |
| 1 | NORMAL | 74 | 94.1 |
| 13 | RESERVE_MONW | 4 | 40.0 |
| 11 | RESERVE_PLAY | 4 | 28.5 |
| 10 | RESERVE_REC | 10 | 10.9 |
| 15 | RESERVE_APL | 1 | 4.0 |
| 5 | NORMAL_IMG | 1 | 0.2 |

**top 单笔**：NORMAL_MONYC 232.06 MiB×2、RAW_RCM 100 MiB×2、YC 99 MiB×3、NORMAL_IMGMAIN 69 MiB×6、NORMAL_MONYC 46.88 MiB×?。

**对比 2026-12-03 快照**（119 槽 / 1771.61 MiB，NS 1274.61 / S 497.00）：
- 现在 +3 槽、+20.87 MiB（+1.18%）。
- 增量：`RESERVE_PLAY` 10.5→28.5 MiB（3→4 槽，+18 MiB）；`NORMAL_MONYC` 581.9→584.8 MiB（5→7 槽，+2.9 MiB）；其余 attr 不变（NORMAL_IMGMAIN 425.0、YC 297.0、RAW_RCM 200.0、LIMITED1G_YC 108.0、NORMAL 94.1、RESERVE_MONW 40.0、RESERVE_REC 10.9、RESERVE_APL 4.0）。
- 两次快照相隔 14 天，但无法仅凭两次判断“泄漏”；需连续采样观察趋势。

## 2. RTOS 内存（账本 + 实时任务栈）

| 组成 | MiB | 说明 |
|---|---:|---|
| RTOS 镜像 | 1.65 | rtos.bin |
| RTOS BSS / 系统内存 | 54.92 | 启动 stub 清零区间 |
| TCB 池（510 槽） | 0.16 | 0x4_17D7D010 |
| 栈区（保留） | 18.81 | 508 个任务栈连续区 |
| compress_pr 镜像 | 34.48 | 运行时镜像 |
| postboot 模块窗口 | 14.72 | postboot 1/3/5 |
| **静态小计** | **124.74** | |
| 固定缓冲（video 180 + audio 1.5 + IPC 0.77） | **182.27** | 不走 SMU |
| **SMU 动态 buffer** | **1792.48** | 本次实时值 |
| **RTOS 侧已知占用合计** | **≈ 2099.49 MiB ≈ 2.05 GiB** | 不含 Linux 160 MiB、loader1 55 MiB |

**RTOS 任务栈（实时 TCB 池扫描）**：
- 508 任务：已用 **0.321–0.339 MiB / 保留 17.65 MiB = 1.82–1.92%**（`top−SP` 当前值，不是历史最高水位；不同瞬间略有变化）。
- 最高：TSK1062 44,512 B（41.8%）、TSK1152 3,088 B（25.1%）、ISPBM1 2,336 B、TSK1032 1,936 B、TSK1150 1,904 B。

**Linux RAM**：约 37.6% 已用（可用约 84 MiB / 134 MiB），与 RTOS/SMU 独立。

## 3. 口径与限制

- **SMU = RTOS/应用里的 `smuc` buffer 分配器**，不是独立处理器；SMU 表只记录“谁分配了多大/在哪个 PA”，**不读 buffer 内容**，因此不会进入安全内存。
- SMU 池容量 7471 MiB 是固件常量；`账本空闲` 是账面值，**不等于 Linux 可读空闲**（0x48 读窗口仅低 2 GiB；报告 255 更正）。
- RTOS 侧没有单一“已用/总内存”计数器；2.05 GiB 是已证实区域的账本合计；`BSS 54.92 MiB` 与 `栈区 18.81 MiB` 是保留容量，不是实际写满量；任务栈只统计了 508 个应用任务（TID 1/2 未计入）。
- SMU 已用量随相机模式/连拍/录像变化；本次为 23:29 静置取景状态的值，建议在取景/录像/回放时分别刷新对比。


## 4. 接入高频采样（v2.0）

- `readmem.elf` 新增 `mem` 模式：相机内只读 mmap `SMU_FLAG` + `SMU_USED` + TCB 池，扫描后只回一行
  `MEM smu_used=… smu_active=… smu_ns=… smu_sec=… stk_used=… stk_res=…`。
- 高频采样每一帧用 `Console.sampleWithMemory()` 把 `/proc`/RTOS 计数与 `readmem mem` 拼在同一次 shell 往返里，
  写入 CSV 的 `smu_used_mib, smu_active, smu_sec_mib, rtos_stack_used_kib, rtos_stack_res_kib` 列。
- 图表改为 1200×900：CPU、Linux RAM、SMU 已用（0–8000 MiB，虚线 7471 池）、RTOS 任务栈（0–20 MiB，虚线 17.65 保留）；
  第二行统计卡为 SMU 已用、SMU 槽、RTOS 账本、RTOS 任务栈。
- 真机实测（2026-12-17 23:38，10 s）：**51 个样本 / 4.98 Hz**；51/51 行 SMU/RTOS 列完整；
  SMU 1792.48→1795.36 MiB、122–125 槽；任务栈 319.44–367.44 KiB；`sampleWithMemory` 单次 25–53 ms（中位 26 ms）。
- 23:38 前后相机处于重负载状态时 SMU 曾达 271–274 槽 / 3.97–4.02 GB，随后回落；说明 SMU 占用是动态的，必须随采样连续记录。

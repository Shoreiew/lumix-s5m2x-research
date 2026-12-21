# CamTop 性能监测软件（LUMIX DC-S5M2X）

macOS 原生只读性能监视器，面向 **Panasonic LUMIX DC-S5M2X（V2.7，SC2006B / Milbeaut M20V）**：通过相机的 USB-C 调试控制台（`04da:2380`）读取 RTOS 三核 + Linux CPU3 的占用率、508 个 RTOS 任务的逐任务占用与栈用量、Linux RAM、**SMU 内存账本**与 **RTOS 内存/任务栈**，并支持后台高频采样与自动出图。

**当前版本：v2.8（build 20）** · macOS 14+ · Apple Silicon（arm64）

> **只读承诺**：只通过 `/dev/exmem`（cached mapping，只读）与 `/proc` 读取；**不写相机 RAM、不写 NAND/固件、不写 SD 卡**；不发送 PLAY+半快门。读取 SMU 账本时只读 `SMU_FLAG`/`SMU_USED` 表，不读分配的 buffer 内容。需要相机正常开机并已启用 USB-C 调试控制台（`04da:2380` → `/dev/cu.usbmodem*`）。相机不在线时可用「日志回放」查看已有 CSV。

## 一、软件（可直接运行）

| 路径 | 说明 |
|---|---|
| [软件/CamTop.app](软件/CamTop.app) | macOS App（ad-hoc 签名；解压即用 / 直接打开） |
| [软件/CamTop-Mac.zip](软件/CamTop-Mac.zip) | 同版本压缩包（约 0.6 MB，SHA-256 见下） |

- `CamTop-Mac.zip` SHA-256：`d4ca1b1c2a52242723520f8f71babc11abf75686a30d8a76fc0fb1e1a59356bf`
- 首次打开若被 Gatekeeper 拦：右键 → 打开；或 `xattr -dr com.apple.quarantine CamTop.app`。
- 启动：双击 `CamTop.app`，点「连接相机」；或命令行 `open -n CamTop.app --args --auto-connect`。
- 关闭占用 `/dev/cu.usbmodem*` 的终端/串口工具，否则连不上。
- 无相机时可打开已有日志：顶部「日志回放」。

> **v2.8（build 20，2026-12-21）— 真状态 + 就绪队列 + 单进程采样 + 硬件占空比**：① 等待分析改为 **state43 真状态**：`+0x43`（0 空闲/1 就绪·运行/2 等待/4,6 挂起/8 休眠）+ `+0x18` 等待对象；UI 显示 `等CPU%`（state1 且不在 B）与 `等待对象`；`readmem states` 输出 `mode=state43 avg_run/avg_rdy/avg_wait/avg_other` 与 `ST run/rdy/wait/other/wake/wobj`，旧 Q2 日志兼容；② `readmem rdy` 单进程快照 + 自动重试（`attempts=`）；③ `readmem tick [mem]` 单进程取 Linux `/proc` + RTOS 时钟/空闲，替代 9–10 次 fork+exec；④ `readmem hw [ms] [hz]` 500 Hz 轮询：GPU2D 引擎 busy 占空比；CNN/XM6 仅唤醒态（非算力利用率）；⑤ v2.6 `trace` + `trace_analyzer.py`，v2.7 `rdy`。真机验收（2026-12-21 13:53–13:54，低负载）：`tick` CPU **42.6/19.5/34.9%**；`states` 60 样本/2.95 s：**运行 3.0 / 等CPU 6.2 / 等待 306.8 / 休眠·其它 192.0**；`rdy` **5/5 一致**；`trace` 3 s CPU 49.5/17.2/35.8%；`hw` 1500 样本 GPU 0.0%、NPU/DSP 唤醒态 100%（非利用率）。16 项测试 PASS、`--offline-check` PASS；zip SHA-256 `d4ca1b1c2a52242723520f8f71babc11abf75686a30d8a76fc0fb1e1a59356bf`。详见 [文档/v28-真机验证与状态口径-20261221.md](文档/v28-真机验证与状态口径-20261221.md)。

> **v2.5（build 17，2026-12-20）逻辑修正**：① 等待分析旧「就绪%」更正为 **Q2（旧称就绪）**——它不是 CPU 就绪队列，不能读作“等 CPU”；`readmem states` 输出 `q2`/`avg_q2`（仍兼容旧 `ready` 日志）；UI 增加「活跃/休眠」列与说明；② 等待/Q2 采样可**导出 CSV + JSON**（508 任务 + busy/core/priority/active/wake/s + 元数据）；③ 串口健壮性：打开控制台 20×150 ms 重试、连接时 2.5 s echo 探针、无响应时明确提示并自动重试，修复 live→scan 串口交接竞态；`readmem` 加 `v2.5-q2` 版本标记（旧 ELF 自动重传）；④ 逐核任务说明补 `core`=亲和掩码（静态绑核）与核分工；测试覆盖 q2/旧 ready 兼容/导出/等待页渲染。详见 [文档/cpu-wait-recheck-20261220.md](文档/cpu-wait-recheck-20261220.md) 与 [文档/direct-af-video-measurement-plan-20261220.md](文档/direct-af-video-measurement-plan-20261220.md)。

## 二、功能

### 1. 总览
每秒刷新：Linux CPU3 忙碌率、Linux 内存占用/明细、RTOS 三核忙碌率（基于空闲任务计数与约 1 秒滑动窗口）、三核空闲原始计数、负载/线程/运行时长/缓存/缓冲/Swap/CMA/RTOS 时钟速率；自动写 `CamTop-实时-*.csv`。v2.4 起另含 **加速器 / 专用模块** 面板（9 类任务代理 + GPU/NPU/DSP 只读硬件探测）。

### 2. 任务明细（508 个 RTOS 任务）
读取整张 TCB 池（176 KB，43 页）：每任务 CPU%、**非CPU%**、a/b tick、优先级、绑核、模块（compress_pr/postboot1/3/5，名称下方显示）、栈已用/大小、入口地址；支持 5/10/30/60 s **单次深度扫描** 与 **连续记录**。完成后默认显示「逐核任务」（CPU0/1/2 分页 Top10 + 其余 + 空闲 + 未归属），可切「功能分组」「任务列表（508）」「加速器」（9 类准确归属 + 只读硬件探测）「等待分析」（只读状态采样 20 Hz + 非CPU%）。

### 3. 采样（后台高频采样 → 自动出图）
- 频率 **5 Hz（200 ms）/ 2 Hz / 1 Hz**，时长 **10 / 30 / 60 s / 连续**（默认 5 Hz、30 s）；后台 Task 运行，可切页/操作相机。
- **同一采样帧同步采集**：
  - CPU0 / CPU1 / CPU2（RTOS）+ Linux CPU3 占用率；
  - Linux RAM（`MemTotal−MemAvailable`）；
  - **SMU**：已用 MiB、槽数、安全/非安全拆分；
  - **RTOS**：任务栈已用/保留（508 任务 `top−SP` 合计）；
  - **各核 Top3 任务**：用相邻两次 TCB 计数器差值（约 200 ms 窗口，与任务扫描同一 busy 公式；排除 idle 与多核 GPU 任务）；
  - **加速器任务代理（v2.4）**：`ACC` 行同步返回 9 类任务 busy 合计（GPU/NPU-AI/AF/ISP/postboot3/postboot1/postboot5/Sensor/Audio）。
- 结束自动生成 **1200×1250 图表**（2× 导出 2400×2500），页面直接显示：
  - CPU 四线、Linux RAM、SMU 已用（0–8000 MiB，虚线 7471 MiB 池）、RTOS 任务栈（0–20 MiB，虚线 17.65 MiB 保留）、**加速器任务代理（自动刻度，6 条线：GPU/NPU/AF/ISP/postboot3/postboot1）**；
  - 第一行统计卡：各核/Linux/RAM 平均+峰值；第二行：SMU 已用、SMU 槽、RTOS 账本、RTOS 任务栈；第三行：GPU/AF/NPU-AI/ISP/postboot3/postboot1 平均+峰值；
  - **各核峰值 Top3 卡片**：标出该核占用率最高的采样点（峰值% + 时间），列出同一采样点 busy 最高的三个任务，每行显示 **TSK 编号 + 中文业务说明 + busy%**。
- 实测：10 s 采到 51 样本（4.98 Hz），`sampleWithMemory` 单次约 25–55 ms。
- 输出：`~/CamTop记录/CamTop-高频-<stamp>.csv`（**29 列**，含 `smu_used_mib,smu_active,smu_sec_mib,rtos_stack_used_kib,rtos_stack_res_kib,acc_gpu_pct,acc_npu_pct,acc_af_pct,acc_isp_pct,acc_pb3_pct,acc_pb1_pct,acc_pb5_pct,acc_sensor_pct,acc_audio_pct,top0,top1,top2`）与 `CamTop-采样图表-<stamp>.png`。

### 4. 加速器 / 专用模块（v2.4）
- **9 类任务代理**：GPU 5（`GPUS000/001`、`GPUU000/001/002`）、NPU/AI worker 2（`IAOPTSK`+`SCOJTSK`）、AF 专用 5（`IAFPTSK`+`ISPFAM0/1`+`ISPFAS0/1`）、ISP 76、postboot3 74、postboot1 7、postboot5 11、Sensor 12、Audio 2。**任务 busy 合计不是硬件引擎利用率**；NPU/DSP 无独立 TCB；NPU-AI 与 AF 分开；postboot3 74 不再统称 VCL，postboot1 7 不再统称图形（均按入口区间、待细分）。
- **只读硬件状态快照**（按钮「只读探测 GPU / NPU / DSP」；独立 `readmem hw`，不进入高频采样主循环）：GPU2D `HI_IDLE_STATE`（`0x16E00004`，12 引擎 idle bits）+ model；CNN `CNN_CTRL1.CACTIVE`（`0x1D0000C4` bit4）；XM6 `PSUMON0`（`0x1D000054`，CORIDLE0/1 bits 3/19）。依据 GPL `snidsp`/443 `galcore` 定义；优先 `/dev/mem`、回退 `/dev/exmem`，仅读状态寄存器。**2026-12-20 真机验证通过（`/dev/mem`）**：GPU2D `HI_IDLE_STATE=0x7FFFFFFF`（全 idle）、`CHIP_MODEL=0x355`；CNN `CNN_CTRL1=0x0000F411`（`CACTIVE=1`、`CSYSACK=1`，活跃）；XM6 `PSUMON0=0x00030003`（`CORIDLE0/1=0`，core0/1 活跃）。失败只显示失败，不影响采样/任务监测。
- **v2.8 占空比轮询**：`readmem hw <ms> [hz]` 最高 500 Hz；GPU2D `HI_IDLE_STATE` 12 引擎 idle bits → 真实引擎忙占空比；CNN `CACTIVE` / XM6 `CORIDLE` 只是唤醒/电源使能态，**不是算力利用率**（低负载可恒 100%）。真机 3 s/500 Hz（1500 样本）：GPU 0.0%、NPU/DSP 唤醒态 100%；UI 已明确标注“非算力利用率”。单次快照 `readmem hw` 仍保留。
- 真实扫描夹具计数：GPU 5/0.19%、NPU-AI 2/0.28%、AF 5/1.70%、ISP 76/28.73%、postboot3 74/0.00%、postboot1 7/9.31%、postboot5 11/0.07%、Sensor 12/0.68%、Audio 2/0.00%（508=416+7+74+11 模块对账）。详见 [文档/task-identity-wait-audit-20261219.md](文档/task-identity-wait-audit-20261219.md)。

### 5. 等待 / 状态分析（v2.4 Q2 → v2.8 state43）

> **v2.8 起以 state43 为准（推荐）**：`readmem states` 默认 `mode=state43`，直接读 TCB `+0x43` 状态与 `+0x18` 等待对象，输出 `run / rdy / wait / other + wake/wobj`：`run`=B[0..2] 命中；**`rdy`= +0x43==1 且不在 B（真正等 CPU）**；`wait`=+0x43==2（事件/IO/对象等待）；`other`=0/4/6/8；`rdy` 含空闲任务。`readmem rdy` 单进程快照 + 自动重试（`attempts=`）独立验证：`state1==ready 环成员`、0 环错误、B⊂state1。低负载真机：30 次 13 次一致，state1=3–13、等CPU=0–10；某次 13 就绪/3 运行/10 等CPU（8 个非空闲）。v2.8 验收 60 样本/2.95 s：**平均 3.0 / 6.2 / 306.8 / 192.0**，`rdy` 5/5 一致。详见 [文档/v28-真机验证与状态口径-20261221.md](文档/v28-真机验证与状态口径-20261221.md)。
- **非CPU% = 100 − busy%**（单核任务；多核 busy 可 >100 → 显示 0）；任务列表新增「非CPU%」列。offCPU 包含等待对象、排队/休眠等，**不等于 wait%**，也不是 CPU 排队时间。
- **旧 v2.5 口径（仅读旧日志/历史；v2.8 已由 state43 取代）**：任务明细 →「等待分析」→ 选 3/5/10 s；旧 `readmem states` 输出 run/q2/wait/other + wake，只读采样 508 任务：
  - **运行** = active/current 数组 B `0x1_17D295A0` 命中（+8×core；579/580 验证）；
  - **Q2（旧称“就绪”，2026-12-20 勘误）** = next/prev 链终端在 `[0x117D29500,0x117D2A638)`；**该区间不是 CPU 就绪队列**：含 192 个 `a_ticks=0`、busy=0 的休眠/待激活任务（Q2=100%）+ 3 个 idle + 部分活跃任务；CPU 空闲 56–90% 时其合计却远超空闲 → **不能当作“等 CPU”**。仅作未定等待 Q2；
  - **等待** = 队列链指向邮箱/信号量/队列等待对象（如 IAFPTSK→`0x117DD5710`、IAOPTSK→`0x117DD5750`、SCOJTSK→`0x117DD5690`、TSK1042→`0x117DD1D90`、GPUS000→`0x117DC2090`）；
  - **其它** = 自链/0/未分类（离线 TCB dump：202 ready / 298 wait / 8 other；8 自链 TSK1001/TSK1044/TSK1119/VIFPVL0/VIFPVE0/VIFPVT0/VIFPVY0/GPUS001）。
  - 同时给 **唤醒/s**（WAIT/OTHER→READY/RUN 采样迁移计数；20 Hz 下短唤醒可能漏计）。
  - **证据边界**：`+0x20` 已证实是创建属性（248），不是运行状态；上述状态是 TCB 队列链 **结构推断**，并非内核累计等待计时。**2026-12-20 真机 100 样本/20 Hz/5 s：平均每采样 运行 3.0 / Q2（旧称就绪）194.7 / 等待 304.8 / 其它 5.5；IAFPTSK 等待 97.0%/唤醒 0.6/s，IAOPTSK 等待 95.0%/唤醒 1.0/s，TSK1042 等待 83.0%/运行 11.0%/唤醒 0.8/s，ISPBM0 等待 93.0%/唤醒 1.2/s**（AF/AI 等待是对象等待，不是 CPU 占用）。**Q2 不是就绪（见 [文档/cpu-wait-recheck-20261220.md](文档/cpu-wait-recheck-20261220.md)）；旧“就绪 194.7”撤回**。**v2.5 起 UI/导出统一为 Q2（旧称就绪）并删去“等CPU”文案；新增活跃/休眠列**。
- **v2.5 导出**：等待/Q2 采样写 `~/CamTop记录/CamTop-等待-<stamp>.csv`（508 行：name,core,priority,active,busy_pct,run_pct,q2_pct,wait_pct,other_pct,wake_count,wake_per_s）与 `.json`（元数据+任务）；不再手工抄表。
- **怎么读**：低 busy + 高 **等待** = 等事件/IO/对象（非 CPU）；**旧“就绪%”不能读作等 CPU**（Q2 含大量休眠/待激活任务，见勘误）；高 **其它** = 休眠/未启动（事件驱动常态）。busy% 以空闲计数为准，run% = B 指针命中（可信，但 20 Hz 对短任务低估）。当前三核非空闲 37.5–44.0% / 10.2–18.7% / 30.9–44.0%（无核饱和）；**v2.8 已接入 `+0x43` 真状态与 ready 环并由 `rdy` 验证；此前“未定位”已解决（见上）**。
- **CPU 峰值 / 多核均衡（2026-12-20 追加，1008 个 1 s 实时样本）**：CPU0 均值 40.0%（max 55.0）、CPU1 15.5%（max 48.8）、CPU2 39.7%（**max 82.1%**）；**CPU2 有 18 次 >60%、1 次 >80%**，CPU0/1 从未 >60；无 >90、无持续满载。CPU1 在 **1005/1008** 样本中为最低负载核；亲和 **242/141/120/5**（单核静态绑定；GPU 5 个 multi，busy≈0.2% 可忽略）→ CPU1 余量对 CPU0/2 绑定任务不可用，但当前三核均未饱和。**CPU2>60% 的 18 个样本里 CPU1 也升到均值 28.3%（max 48.8）**，最高峰 09:03:21 = CPU0 47.2 / CPU1 47.3 / CPU2 82.1——不是“CPU2 爆满、CPU1 闲置”；峰值窗口与切换显示/插 SD 等人工操作重合，需事件标记复测才能定因。CPU 占用/多核调度对等待的定量影响仍需真实状态字/就绪队列或 wake→run 延迟。详见报告 §6。
- **「关直方图等显示功能提高追焦」**：报告库暂无直接真机 A/B 证据；属**待验证假设**。用等待分析做 ABBA：固定场景/曝光/帧率/AF 模式，开/关直方图各采 10 s，比较 IAFPTSK/IAOPTSK/SCOJTSK 的 wait%、wake/s（旧 ready% 已不作 CPU 排队指标）、ISP/postboot1/postboot3/GPU busy%，并对照 AF 实际节奏/日志；仅 CPU 降低而 AF 节奏不变不能称“提高追焦性能”。详见审计文档 §2.4。
- **2026-12-20 真机 A/B（ON→OFF→OFF→ON，ABBA）：未发现“关直方图→AF 等待下降/CPU 降低”的证据**。每条件 5 s 扫描 + 10 s 20 Hz 状态采样（200 样本）：全机平均状态几乎一致（ON 旧称就绪(Q2) 194.5–194.8 / 等待 304.7–304.8；OFF 194.4–194.5 / 305.0–305.1）；TSK1042/1043、ISP 前端与 VIF 的 wait/Q2/run/wake 基本重合；IAFPTSK ON 均值 wait 96.3% vs OFF 98.0%、wake 0.67 vs 0.35/s，但 **ON1b 为 98.0% / 0.4/s 与 OFF 一致（ON 组内不一致）**；CPU busy 轮间波动（CPU2 30.9–42.3%）远大于任何疑似效应。**结论：本次未观测到关直方图提高追焦链或降低 CPU 负载；仅测调度/CPU 代理，不等于 AF 实际速度/准确度**。详见 [文档/ab-histogram-20261220.md](文档/ab-histogram-20261220.md)（含原始状态/扫描 CSV/脚本）。**口径勘误（2026-12-20）**：旧“就绪%”实为 Q2 未定等待（含 192 个 a_ticks=0 任务），**不是 CPU 排队**；请见 [文档/cpu-wait-recheck-20261220.md](文档/cpu-wait-recheck-20261220.md)。

- **2026-12-21 00:30–00:47 更新（D2 更正）**：21:59 旧“D2（全显示 ON）”与 00:30 录像1 任务签名相关 0.98；只开显示叠加（00:27）活跃 57、CPU 41.9/11.1/46.4%；但拔电池后“显示叠加全开 + 4K30 录像”三次扫描仅 CPU 38–39/32–36/78–83%、活跃 118–120，**没有复现 D2 的 CPU0/1（~64/55）**。→ 旧 D2 归因作废，D2/00:30 的 CPU0/1 来源仍未定位（可能拔电池前录制档位/码率、AF 模式/场景等）。**直接 AF 仍缺；无“关显示提高追焦”的证据，也不能严格说绝对不存在。** 详见 [文档/v28-真机验证与状态口径-20261221.md](文档/v28-真机验证与状态口径-20261221.md) §3。

### 5.1 直接指标：AF 合焦时间 / 追焦成功率 / 视频流畅度（方案 + 工具）

> 2026-12-20 直方图 A/B 只测了调度/CPU 代理；**AF 实际合焦时间、追焦成功率、视频帧节奏需要录像/PTP 直接测量**。当前不要求用户手动录制；**只读调度/CPU 的等待口径复核见 [文档/cpu-wait-recheck-20261220.md](文档/cpu-wait-recheck-20261220.md)**（旧 ready→Q2 勘误、三核负载/活跃任务分析）。录像/PTP 直接指标作为可选方案保留；PTP `04da:2382` 与当前调试固件 `04da:2380` 互斥。
- **M1 AF-S 合焦时间**：录 1080p59.94p（16.7 ms 分辨率）；目标 ROI 清晰度跌破 `lo` → 连续 ≥`hi` 的恢复时间（median/p90/10 次）；若 PTP 可用则 `0x9405` OneShot + `AFStatus 0xFFFE→0x0000`。
- **M2 AF-C 追焦保持率**：移动目标模板跟踪 ROI，`in_focus_pct`（清晰帧占比）、失焦段数/最长失焦/重锁时间、跟踪低分帧；每档 3×20 s。若 PTP 可用则加 AFStatus 锁定占比。
- **M3 视频流畅度**：解析 `stts` 帧间隔（median/min/max/jitter、>1.5× 缺口）、解码帧数、近重复/冻结帧、目标逐帧位移跳变；1080p60 与 4K30。
- **M4 显示内容梯度**：D0 最少 / D1 标准 / D2 丰富（直方图+水平仪+网格+对焦峰值+斑马纹等），D0→D1→D2→D2→D1→D0（ABBA），其余参数固定；每档做 M1/M2/M3 + CamTop 5 s 扫描/10 s 状态采样。
- **工具**：[源码/tools/video_focus_analyzer.py](源码/tools/video_focus_analyzer.py)（OpenCV 解码 + 自解析 MP4/MOV `stts`；已用 1080p60/4K30 样本与合成 AF-S/追焦验证：510/270 帧、恢复 983/500 ms、跟踪位移/失焦段）。详见 [文档/direct-af-video-measurement-plan-20261220.md](文档/direct-af-video-measurement-plan-20261220.md)。


### 6. SMU / RTOS 内存（采样页 · 按需刷新）
点「刷新 SMU/RTOS 内存」：只读 `SMU_FLAG`（PA `0x4_172A6C20`，4000 B）+ `SMU_USED`（PA `0x4_11E4C020`，648000 B）+ TCB 池（PA `0x4_17D7D000`，176128 B），约 0.8–3 秒。显示：
- SMU 已用 / 池 7471 MiB / 百分比 / 槽数 / 非安全·安全 / attr Top5；
- RTOS 账本：静态 124.7 + 固定缓冲 182.3 + SMU 动态 ≈ 2.05 GiB 量级；任务栈实时占用与最高任务；
- Linux RAM（134 MiB 内存区，独立于 RTOS/SMU）。

> 口径：SMU 是 RTOS 的 `smuc` buffer 分配器，不是独立处理器；“账本空闲”不等于 Linux 可读空闲（`0x48` 受低 2 GiB 窗口限制）；RTOS 账本为已证实区域合计，不是单一 OS 计数器。详见 [文档/smu-rtos-memory-20261217.md](文档/smu-rtos-memory-20261217.md)。

### 7. 日志回放 / SD 离线记录
自动保存的实时/任务/任务连续/高频 CSV 回放；支持从 SD 卡离线记录（方案 B）导入后回放。移除的旧功能：手动逐核记录条、模拟器记录入口/场景资源（v2.1 起）。

## 三、中文业务说明与证据等级

峰值 Top3 与任务表角色列共用 `taskBusinessHint`：
- 命名任务按子系统：对焦/AI、ISP 前端/后端/控制（Bayer 主控/通用/校准/统计、固定模式、HDR、LTM、TDNR、RSZ 等）、显示/取景 VIF、传感器、GPU/UI、音频、IPC、外设/中断/定时器、按键/串口/JPEG；
- 匿名 `TSK####` 只使用有证据的归属：**TSK1042=主事件循环（预览/拍摄状态机）**、**TSK1043=raw 文件 worker（DNG/CameraIFD）**、**TSK1173/2253/4307=PBLM 归约任务1/2/3（AF 相位检测）**、**TSK4285=图形/显示主任务（postboot1）**、**TSK4304=菜单/UI（待证）**、**TSK2055=传感器 IMS 串行任务**、**TSK4298=镜像加载/更新（待证）**、**TSK1119=HJ Shell（自建）**；其余统一「其他匿名任务（待证）」。
- 依据与边界（含 443-S5M2X_V27 交付包核对、443 指出匿名任务不在 127 模板表、236-b“子系统”列实为 TID+155、577 的 next-array 勘误）：见 [文档/task-identity-443-20261217.md](文档/task-identity-443-20261217.md)。
- **v2.4 归属修正**：`NPU/AI worker` 仅 IAOPTSK+SCOJTSK（2）；`AF 专用任务` IAFPTSK+ISPFAM0/1+ISPFAS0/1（5，单列，不算 NPU）；postboot3 74 任务（混合 VCL/回放/摄像头，仅 12 名有 VCL 待证提示）不再统称 VCL；postboot1 7（仅 TSK4285 有图形/显示证据）不再统称图形。详见 [文档/task-identity-wait-audit-20261219.md](文档/task-identity-wait-audit-20261219.md)。

> 标「待证」的是推断或仅有间接证据，不应当作已证实业务。

## 四、源码与构建

```
CamTop性能监测软件/
├── README.md / PUBLISH-NOTES.md
├── 源码/
│   ├── Source.swift        数据/协议层：Linux/RTOS 采样、TCB/任务扫描、SMU 表解析、CSV、日志
│   ├── CamTop.swift        SwiftUI 界面：总览 / 采样 / 任务明细 / 日志回放
│   ├── Tests.swift         开发期回归测试（见下）
│   ├── RealCheck.swift     命令行任务扫描（realcheck）
│   ├── build.py            打包脚本（swiftc + 资源 + ad-hoc 签名 + zip）
│   └── tools/              相机端工具源码与预编译：readmem.c/.elf、camrec.c/.elf、camcore.c/.h、
│                           camhost.c、dfsprobe.c、sdprobe.c、sdprep.py、sdimport.py、exfat_resolve.py、
│                           upload_elf.py、analyze_logs.py、make_load_chart.swift、make_task_core_chart.swift、trace_analyzer.py、camera_console.py
├── 软件/                   CamTop.app、CamTop-Mac.zip
├── 文档/                   SMU/RTOS 内存、性能影响分析、443 任务身份核对、任务身份与等待分析复核（20261219）等
└── 预览/                   真实采样图表、采样页、逐核任务图、加速器面板、加速器采样图表
```

**构建（macOS 14+，Xcode Command Line Tools / `swiftc`）**

```bash
cd 源码
python3 build.py
CamTop.app/Contents/MacOS/CamTop --offline-check
```

`build.py` 调 `swiftc -O -target arm64-apple-macos14.0 Source.swift CamTop.swift`，复制 `tools/readmem.elf`、`tools/camrec.elf` 到 App 资源，ad-hoc 签名并生成 `CamTop-Mac.zip`。

**相机端 `readmem.elf` 重编（aarch64 静态、无 libc）**

```bash
cd tools
clang --target=aarch64-linux-gnu -ffreestanding -nostdlib -static -O2 -fno-pie -fno-pic \
  -fno-stack-protector -fno-builtin -c readmem.c -o /tmp/readmem.o
/opt/homebrew/bin/ld.lld -static -s -o readmem.elf /tmp/readmem.o start.o
```

`readmem.elf`（**v2.8-bot，32072 B**）同时被 App 上传到相机 `/tmp/readmem`（只读 `/dev/exmem` 与 `/proc`）；App `ensureTool` 期望 `readmem v2.8-bot`（旧版自动重传）。支持：`probe/dump/hex`、`tick [mem]`（单进程 `/proc`+RTOS 时钟/空闲；`tick mem` 追加 MEM/TOP/ACC）、`mem`、`hw [ms] [hz]`（只读 GPU2D/CNN/XM6；500 Hz 占空轮询）、`states <ms> [hz]`（默认 state43 真状态 + 等待对象）、`trace <ms> [hz]`（200 Hz run-slot）、`rdy`（单进程就绪队列快照 + 自动重试）。`trace_analyzer.py` 分析 trace（每核 busy/Top/p95/周期/抖动/候选交接）。**2026-12-21 真机验收通过**；`states` 旧 Q2 仅用于读旧日志。旧 `hw` 单次快照仍可用。

**测试**

`Tests.swift` 为开发期回归套件（解析、CSV 往返、渲染、PTY 模拟等）；其中部分用例依赖**未随公开包发布**的本地夹具（`sd-fixture`、`smu-fixture` 与模拟器 TCB dump）。公开包不包含这些二进制 dump；应用构建与运行不依赖 `Tests.swift`。完整测试在内部研究仓库运行。

## 五、安全边界与限制

- 只读：不写相机 RAM/NAND/固件/loader/RTOS 代码；不写 SD 卡；不触发 PLAY+半快门；不 kill `usbd`/`ua`。
- `readmem mem` 仅读取低 2 GiB 内的 SMU 账本与 TCB 池；不读取分配的 buffer 内容。
- 相机端 `readmem.elf`/`camrec.elf` 会在 `/tmp` 写入临时工具与 `.camtop_tcbprev.bin` 状态（tmpfs，非持久化；不落 NAND/SD）。
- SMU 已用量随相机模式变化（实测静置约 1.8 GiB，重负载瞬间曾达 ~4.0 GB）；必须在采样中连续观察。
- 采样率受串口往返限制；界面显示实际 ≈Hz。峰值 Top3 为约 200 ms 窗口的 TCB 计数器差值，idle 与多核 GPU 任务不计入单核 Top3。
- 业务标签中「待证」为推断；不能将本工具数据当作厂商官方口径。
- `readmem hw [ms] [hz]` 只读映射 GPU2D `0x16E00000`（0x1000）与 DSP/CNN `0x1D000000`（0x100）状态寄存器；不写寄存器、不改时钟/电源。GPU2D 为真实引擎忙占空比；NPU/DSP 仅为唤醒/电源态（低负载可恒 100%，非算力利用率）。硬件探测失败不影响采样。
- **v2.8 起**状态为 TCB `+0x43` 真状态 + `+0x18` 等待对象；旧 v2.5 及以前 Q2 队列链推断仅用于历史日志。`rdy` 仍非硬件原子（自动重试只返回一致快照；低负载 30 次 13 次一致）；`trace` 的 `?`（CPU2 0.9–1.3%）未定位；`hw` 的 NPU/DSP 仅唤醒态；20 Hz `run%` 对 <50 ms 短任务低估；`tick mem` 首次无前值时 TOP/ACC 为 0。
- 无 release/deadline → 不能判 deadline miss / 因果；无帧计数器 → 不能判掉帧；无直接 AF 实测；D2 高 CPU0/1 来源未定位；state4/6 真机仍 0。

## 六、文档与预览

- [文档/v28-真机验证与状态口径-20261221.md](文档/v28-真机验证与状态口径-20261221.md)：**v2.8 真机验收**（state43/rdy/tick/hw）、v2.7 低负载/录像测试、D2 更正、状态口径与边界（原始数据见 `文档/v28-verify/`）
- [文档/smu-rtos-memory-20261217.md](文档/smu-rtos-memory-20261217.md)：SMU 1000 槽表、RTOS 账本与任务栈实时快照
- [文档/perf-impact-analysis-20261217.md](文档/perf-impact-analysis-20261217.md)：134 窗口任务回归（谁在拉高 CPU）
- [文档/task-identity-443-20261217.md](文档/task-identity-443-20261217.md)：443 交付包对匿名 TSK 业务归属的核对记录
- [文档/task-identity-wait-audit-20261219.md](文档/task-identity-wait-audit-20261219.md)：加速器归属修正（9 类/508 任务）、TCB 队列链等待口径（旧 ready 已勘误）、直方图假设与 A/B 方案
- [文档/cpu-wait-recheck-20261220.md](文档/cpu-wait-recheck-20261220.md)：2026-12-20 等待口径勘误 + CPU 占用复核（旧 ready→Q2；5 次扫描 + 5 段状态采样；三核负载、活跃任务、Top 占用；为何 Q2 不是等 CPU）
- [文档/ab-histogram-20261220.md](文档/ab-histogram-20261220.md)：直方图 ON/OFF A/B 实测（ABBA；含原始状态、扫描 CSV、分析脚本与结论）
- [文档/direct-af-video-measurement-plan-20261220.md](文档/direct-af-video-measurement-plan-20261220.md)：AF 合焦时间 / 追焦成功率 / 视频流畅度直接测量方案、D0/D1/D2 显示内容矩阵、录像分析工具（待真机）
- 预览：[真实采样图表（含峰值 Top3 中文业务）](预览/freq-chart-real-top3-cn-20261217.png)、[采样页](预览/sampler-page.png)、[逐核任务](预览/core-task-breakdown.png)、[加速器面板](预览/accelerator-panel.png)、[加速器采样图表](预览/freq-chart-accelerators.png)、[等待分析（v2.8 state43 真状态）](预览/wait-analysis.png)、[真机 5 Hz 采样图表（2026-12-20，含加速器）](预览/freq-chart-real-20261220.png)

## 七、许可

代码：**MIT**；文档：**CC BY-NC 4.0**（与仓库根 [LICENSE](../LICENSE) 一致）。仅供研究学习，不提供任何担保；按本工具操作相机产生的风险由使用者自行承担。

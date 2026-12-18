# CamTop v2.4 · 任务身份与等待分析复核（2026-12-19）

> 范围：CamTop 的 508 个 RTOS 任务（TCB）身份/归属；加速器监测的类别语法；等待/就绪时间口径。
> 真机状态：2026-12-19 00:00–00:20 相机未连接（`/dev/cu.usbmodem*` 不存在）。本文的**静态/离线**结论标 ◆；
> 队列状态分类、MMIO 硬件探测为**推断/实验性**（◇/○），需相机在线后复核；不以推断充当实测。

## 1. 任务身份：508 个 TCB 到底是什么

- **数据源**：TCB 池 PA `0x417D7D000`（43 页；槽起点 +0x2B0；步长 0x150；508 槽；TID 3–510）。
  - 名字：`+0x140` char[8]（198 个命名 + 310 个 `TSK####`；310 个 TSK 与镜像静态名表集合一致）。◆ 248/236-b
  - 入口：`+0x28` u64（508/508 与静态 `entry_va` 相同）。◆ 248
  - 亲和：`+0x148`（242×CPU0 / 141×CPU1 / 120×CPU2 / 5×多核 0x7）。◆ 577
  - `+0x20`：**不是运行状态**——503×`0x00021041` + 5×`0x00001041`（仅 GPU 5 任务差 bit17），更像创建属性。◆ 248
  - `+0x00`/`+0x08`：队列链 next/prev；`+0x18`：等待对象/参数（455 个 0、18 个小整数、35 个指针）。◇ 248（本轮离线重读 tcb_pool.bin 复核了取值）
- **模块（入口区间，236-b / 508-task 映射）**，用真实扫描夹具 `real-scan-20261217-195549.csv` 复核：
  - `compress_pr` 应用：**416** 任务（入口 `< 0x11EDB6000`）
  - `postboot1`：**7** 任务（`0x11EDB6000..0x11F3F6000`：TSK1154、TSK4281–4286）
  - `postboot3`：**74** 任务（`0x11F416000..0x11FBF6000`）
  - `postboot5`：**11** 任务（`0x11FC16000..0x11FE00000`：TSK1155/1156、TSK4287–4294/4296）
  - 合计 416+7+74+11 = 508 ✓
- **198 个命名任务**的角色来自任务名/子系统表（236-b）+ 443 入口归属；**310 个 TSK#### 是匿名任务**：
  - 443 的 127 模板表没有 TSK####；函数清单仅覆盖 6/310 个匿名入口；236-b 的“子系统”列不是业务归属。
  - 577 的 CPU0 AF 上下文读数读的是 next 数组，已被 580 勘误 → 旧“AF 决策链”标签（TSK1042/1043/1019/1021/1022）撤回。
  - 目前有证据的少量映射：TSK1042 主事件循环、TSK1043 raw worker、TSK1173/2253/4307 PBLM、TSK2055 IMS、TSK4285 图形/显示、TSK4298 更新相关（待证）、TSK4304 菜单/UI（待证）、TSK2224 等 postboot3 编码器（VCL，待证）。其余保持“其他匿名任务（待证）”。

### 1.1 加速器监测的准确口径（v2.4 已按此修正）

> 原则：**任务 busy 合计 ≠ 硬件引擎利用率**；NPU/DSP 无独立 TCB；不能把 AF 任务算进 NPU，也不能把整个 postboot3 叫 VCL。

| 类别（v2.4） | 任务数 | 成员/判据 | 夹具 busy 合计 | 证据/边界 |
|---|---:|---|---:|---|
| GPU / 2D 图形 | **5** | `GPUS000/001`、`GPUU000/001/002` | 0.19% | 248 §6.A 5 个特殊任务=GPU 服务/用户任务；236-b GPU/UI 组；`+0x20` bit17 仅此 5 个。**CPU 任务代理**，不是 GC355 引擎占比 |
| NPU / AI worker | **2** | `IAOPTSK`（AI/对象检测 worker）、`SCOJTSK`（场景/被摄体判定） | 0.28% | 236-b 角色为◇（由任务名推断）；209 的 VIP 调用链在 `compress_pr` 的 `human_detect_middle → IAN_ObjectDetector`，**未把调用方钉到某个 TCB**。仅 CPU 侧代理 |
| AF 专用任务 | **5** | `IAFPTSK`（AF 回调 worker）、`ISPFAM0/1`、`ISPFAS0/1`（AF 统计） | 1.70% | 236-b；IAFPTSK 阻塞于邮箱 `IAFMQMB`（227/236-b）。**不是 NPU** |
| ISP 图像管线 | **76** | 名字前缀 `ISP*`/`B2B*/B2R*/R2Y*/CNOFL*/CNOTF*/IPU*/RSZ*/HDR*/LTM*/TDNR*/IMTOP*` | 28.73% | 名字分组（236-b）；CPU 侧任务，不是 ISP 硬件占空比 |
| postboot3 模块 | **74** | 入口区间（postboot3） | 0.00% | 74 任务混合 VCL/回放/摄像头（236-b 入口区间）；仅 12 个名字（TSK2224/2227/2247/2182/2226/2225/2246/2185/2190/2212/2223/2228）有“编码器（VCL，待证）”提示。**不再统称 VCL** |
| postboot1 模块 | **7** | TSK1154、TSK4281–4286 | 9.31% | 入口区间；仅 TSK4285 有 443 图形/显示主任务证据，其余待细分。**不再统称图形/显示** |
| postboot5 模块 | **11** | TSK1155/1156、TSK4287–4294/4296 | 0.07% | 入口区间；角色待证 |
| 传感器/读出 | **12** | `SEN_*`、`SRO*` | 0.68% | 236-b 名字分组 |
| 音频 | **2** | `AUD_IN`、`AUD_OUT` | 0.00% | 236-b 名字分组 |
| DSP / XM6 | **无独立 TCB** | CEVA-XM6（EIS/LDC 等） | — | 209/236-b；只能走硬件状态探测（PSUMON0，实验性），或算在 CPU worker/ISP 等间接成本里 |

- 5 个 GPU 任务是多核（aff=0x7），其 busy 会跨核累计（GPU 组总 busy 与“每核未归属”口径分开）；不要拿它当“GPU 利用率”。
- **越界归因已撤销**：旧 `accel` 的 `npu`（7 个 AF/AI 任务合计 1.97%）改为 `npu=2`（0.28%）+ `af=5`（1.70%）；`vcl`（74）→ `pb3`；`gfx`（7）→ `pb1`。CSV 列同步改为 `acc_npu_pct, acc_af_pct, acc_pb3_pct, acc_pb1_pct, …`（9 个加速器列）。
- 真实扫描夹具重算：GPU 5/0.19%、NPU-AI 2/0.28%、AF 5/1.70%、ISP 76/28.73%、postboot3 74/0.00%、postboot1 7/9.31%、postboot5 11/0.07%、Sensor 12/0.68%、Audio 2/0.00%。测试 `testAccelerators` 已断言。

## 2. 等待时间：为什么不能只看 busy%

### 2.1 确定可算的部分（不依赖状态机）

- **busy%**：空闲计数差分（约 1 s 滑动窗口 / 扫描窗口）。它是 CPU 时间份额；单核任务 100% = 该核全程。
- **非 CPU 时间 offCPU% = 100 − busy%**（单核任务；多核 GPU 任务 busy 可 >100 → 显示 0）。
  - 低 busy = 高 offCPU，但 offCPU 包含：等对象（邮箱/信号量/队列）、等 CPU（就绪排队）、休眠/挂起、以及可能的采样误差。
  - 所以 **offCPU ≠ wait%**；它只是“没在 CPU 上”的总量。v2.4 在任务列表/等待分析页单独展示“非CPU%”。

### 2.2 状态采样（`readmem states <ms> [hz]`，20 Hz，推断）

基于 579/580 的 active/current 数组 **B = `0x1_17D295A0`**（+8×core，3 个 RTOS 槽；不是 next 数组 A `0x1_17D2A638`）与 TCB 队列链：

| 状态 | 判据（`readmem.c`） | 含义 |
|---|---|---|
| RUN | 该 TCB 地址等于 B 任一槽的 active 指针 | 采样瞬间正在运行 |
| READY | TCB 的 next/prev 链终端落在**调度器/就绪区** `[0x117D29500, 0x117D2A638)`（如 `0x117D295D8`、`0x117D29620`） | 就绪、等 CPU 调度（runnable but not running） |
| WAIT | next/prev 链终端指向**等待对象**（邮箱/信号量/队列控制块，如 `0x117DD....`） | 阻塞等待事件/IO/资源 |
| OTHER | 自链（next=prev=自身）、0、或无法归类 | 休眠/未启动/未分类（需再证） |

**离线证据**（`work/rtosdump/tcb_pool.bin`，508 TCB；无当前数组快照，RUN 未计入）：
- 链终端分类：**202 ready、298 wait、8 other**（8 个自链：TSK1001、TSK1044、TSK1119、VIFPVL0、VIFPVE0、VIFPVT0、VIFPVY0、GPUS001）。
- 与 236-b 已知角色一致：`SEN_M/B2B0M/IDLE0/TSK1002` → ready（`prev=0x117D295D8/0x117D29DC0`）；
  `IAFPTSK→0x117DD5710`、`IAOPTSK→0x117DD5750`、`SCOJTSK→0x117DD5690`、`TSK1042→0x117DD1D90`、`ISPFAM0→0x117DD52D0`、`GPUS000→0x117DC2090` → wait 对象（与 236-b “IAFPTSK 阻塞于邮箱 IAFMQMB”等一致）。
- **不确定性**：`+0x20` 已证实是创建属性（248），不是状态；T-Kernel 的运行时状态字未定位，故本方法是**队列链结构推断**，不是内核累计等待计时。`readmem states` 的 next/prev 链属于“就绪/等待队列头”的语义尚未在真机上逐任务验证；需相机在线后用「让 IAFPTSK/IAOPTSK 工作、看状态迁移」等方法复核。UI 已标注“推断/需真机验证”。

### 2.3 指标解释（等待分析页）

- **wait% 高、busy% 低**：任务在等邮箱/信号量/队列/外设（例如 AF 回调 worker 等事件、GPU 任务等命令）——CPU 不高不是“没工作”，而是被阻塞/串行等待。
- **ready% 高、busy% 低**：任务 runnable 但没被调度——CPU 竞争/优先级/长临界区；此时 CPU 占用可能被其它高优先级任务占着。
- **other% 高**：自链/休眠/未启动；事件驱动任务常态，不能当异常。
- **busy% 高**：真正在 CPU 上；若仍慢，看唤醒次数/帧节奏与下游等待。
- **唤醒/s**：采样中从 WAIT/OTHER 进入 READY/RUN 的迁移次数（20 Hz 下是近似；高频短唤醒可能漏计）。
- 界面同时显示 busy% 与状态占比；**不把 run% 当 busy**（run% 是 20 Hz 瞬时采样，短任务会低估；busy 是空闲计数窗口）。任务列表新增“非CPU%”列（100−busy，多核 task 夹 0）。

### 2.4 「关直方图等显示功能能否提高追焦」——目前证据与验证方案

**检索结论（2026-12-19）**：在 `analysis/*.md` 中未找到“关直方图/减少 OSD 显示 → 追焦变快”的直接真机 A/B 报告；命中的“直方图”主要是 AF/统计数据的直方图或 eSM 行直方图，与“屏幕直方图开销”不是一回事。236-h 的结论是 NPU/GPU 占空比低、瓶颈在 ISP 后端/传感器行时间；`209` §7.4 明确 NPU/GPU 没有硬件计数器。因此该说法目前按**待验证假设**处理，不能引用为已证结论。

可验证机制：直方图/某些屏幕叠加若占用 ISP/GPU/VIF/postboot1 或格式化/合成任务，可能通过 CPU 竞争、总线/内存带宽、显示刷新节拍或 AF 链上的共享资源，提高 IAFPTSK/IAOPTSK/SCOJTSK 的等待/就绪时间，表现为追焦事件处理周期变长；这与“CPU 占用低但任务慢”并不矛盾（可能在等事件/串行队列）。

**A/B 方案（相机在线时）**：
1. 固定场景、曝光、分辨率/帧率（先 30p 与 60p 分开）、AF 模式、相同镜头/目标；关闭自动回放等干扰。
2. 开直方图：任务明细「等待分析」采样 10 s（20 Hz），并做一次 5 s 任务扫描（得 busy%）；记录 CSV。
3. 只切换直方图/单个显示功能（一次一个变量）：关直方图，重复 10 s + 5 s；顺序可反向再各做一轮（ABBA）排除漂移。
4. 比较：`IAFPTSK / IAOPTSK / SCOJTSK / ISPFAM*` 的 wait%、ready%、wake/s；`ISP*`、`postboot1`（TSK4285 等）、`postboot3`、`GPU` 任务 busy%；以及 AF 实际节奏（AF Lab/日志里的帧间隔/追焦反馈；CamTop 本身只测 CPU/状态，不测对焦距离）。
5. 判据：若直方图确有影响，应看到关闭后 AF 链 wait/ready 或 wake 节奏改善，且伴随相关显示/ISP/GPU 任务 busy 下降；若仅 CPU 降低而 AF 节奏不变，则不能称“提高追焦性能”。注意 20 Hz 采样的唤醒漏计、缓存/温升、场景变化等混杂；结论必须带 A/B 原始 CSV 与重复轮次。

## 3. 验证状态与产物（v2.4）

- 离线测试：`./test-camtop` 全 PASS（加速器 9 类归属/计数、ACC 9 列 CSV 往返、`parseStateSample`、`readmem` 解析、预览渲染）。
- 相机离线：`readmem hw`（GPU2D HI_IDLE_STATE / CNN_CTRL1 / XM6 PSUMON0）与 `readmem states` 的**真机运行期验证尚未完成**；UI 标“实验性/推断”。相机连接后应先做：
  - `/tmp/readmem hw`：确认 `/dev/mem` 或 `/dev/exmem` 可映射、返回的 GPU model 是否为 0x355、PSUMON0/CNN_CTRL1 是否合理；
  - `/tmp/readmem states 5000 20`：确认输出 508 条 ST 行、run/ready/wait 分布是否合理，并与 236-b 已知角色对照。
- 相关文件：`tools/readmem.c`（mem ACC 9 类 / hw / states）、`Source.swift`（AccelTaskTick/AccelHWStatus/TaskStateStat/parse）、`CamTop.swift`（加速器面板/等待分析页/采样图表）、`Tests.swift`。

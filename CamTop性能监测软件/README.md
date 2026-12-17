# CamTop 性能监测软件（LUMIX DC-S5M2X）

macOS 原生只读性能监视器，面向 **Panasonic LUMIX DC-S5M2X（V2.7，SC2006B / Milbeaut M20V）**：通过相机的 USB-C 调试控制台（`04da:2380`）读取 RTOS 三核 + Linux CPU3 的占用率、508 个 RTOS 任务的逐任务占用与栈用量、Linux RAM、**SMU 内存账本**与 **RTOS 内存/任务栈**，并支持后台高频采样与自动出图。

**当前版本：v2.3（build 15）** · macOS 14+ · Apple Silicon（arm64）

> **只读承诺**：只通过 `/dev/exmem`（cached mapping，只读）与 `/proc` 读取；**不写相机 RAM、不写 NAND/固件、不写 SD 卡**；不发送 PLAY+半快门。读取 SMU 账本时只读 `SMU_FLAG`/`SMU_USED` 表，不读分配的 buffer 内容。需要相机正常开机并已启用 USB-C 调试控制台（`04da:2380` → `/dev/cu.usbmodem*`）。相机不在线时可用「日志回放」查看已有 CSV。

## 一、软件（可直接运行）

| 路径 | 说明 |
|---|---|
| [软件/CamTop.app](软件/CamTop.app) | macOS App（ad-hoc 签名；解压即用 / 直接打开） |
| [软件/CamTop-Mac.zip](软件/CamTop-Mac.zip) | 同版本压缩包（约 0.5 MB，SHA-256 见下） |

- `CamTop-Mac.zip` SHA-256：`9627962e5274e0b8bcfa99c76137c31898fa910758045b5703ed019bbf6be10f`
- 首次打开若被 Gatekeeper 拦：右键 → 打开；或 `xattr -dr com.apple.quarantine CamTop.app`。
- 启动：双击 `CamTop.app`，点「连接相机」；或命令行 `open -n CamTop.app --args --auto-connect`。
- 关闭占用 `/dev/cu.usbmodem*` 的终端/串口工具，否则连不上。
- 无相机时可打开已有日志：顶部「日志回放」。

## 二、功能

### 1. 总览
每秒刷新：Linux CPU3 忙碌率、Linux 内存占用/明细、RTOS 三核忙碌率（基于空闲任务计数与约 1 秒滑动窗口）、三核空闲原始计数、负载/线程/运行时长/缓存/缓冲/Swap/CMA/RTOS 时钟速率；自动写 `CamTop-实时-*.csv`。

### 2. 任务明细（508 个 RTOS 任务）
读取整张 TCB 池（176 KB，43 页）：每任务 CPU%、a/b tick、优先级、绑核、栈已用/大小、入口地址；支持 5/10/30/60 s **单次深度扫描** 与 **连续记录**。完成后默认显示「逐核任务」（CPU0/1/2 分页 Top10 + 其余 + 空闲 + 未归属），可切「功能分组」「任务列表（508）」。

### 3. 采样（后台高频采样 → 自动出图）
- 频率 **5 Hz（200 ms）/ 2 Hz / 1 Hz**，时长 **10 / 30 / 60 s / 连续**（默认 5 Hz、30 s）；后台 Task 运行，可切页/操作相机。
- **同一采样帧同步采集**：
  - CPU0 / CPU1 / CPU2（RTOS）+ Linux CPU3 占用率；
  - Linux RAM（`MemTotal−MemAvailable`）；
  - **SMU**：已用 MiB、槽数、安全/非安全拆分；
  - **RTOS**：任务栈已用/保留（508 任务 `top−SP` 合计）；
  - **各核 Top3 任务**：用相邻两次 TCB 计数器差值（约 200 ms 窗口，与任务扫描同一 busy 公式；排除 idle 与多核 GPU 任务）。
- 结束自动生成 **1200×1040 图表**（2× 导出 2400×2080），页面直接显示：
  - CPU 四线、Linux RAM、SMU 已用（0–8000 MiB，虚线 7471 MiB 池）、RTOS 任务栈（0–20 MiB，虚线 17.65 MiB 保留）；
  - 第一行统计卡：各核/Linux/RAM 平均+峰值；第二行：SMU 已用、SMU 槽、RTOS 账本、RTOS 任务栈；
  - **各核峰值 Top3 卡片**：标出该核占用率最高的采样点（峰值% + 时间），列出同一采样点 busy 最高的三个任务，每行显示 **TSK 编号 + 中文业务说明 + busy%**。
- 实测：10 s 采到 51 样本（4.98 Hz），`sampleWithMemory` 单次约 25–55 ms。
- 输出：`~/CamTop记录/CamTop-高频-<stamp>.csv`（20 列，含 `smu_used_mib,smu_active,smu_sec_mib,rtos_stack_used_kib,rtos_stack_res_kib,top0,top1,top2`）与 `CamTop-采样图表-<stamp>.png`。

### 4. SMU / RTOS 内存（采样页 · 按需刷新）
点「刷新 SMU/RTOS 内存」：只读 `SMU_FLAG`（PA `0x4_172A6C20`，4000 B）+ `SMU_USED`（PA `0x4_11E4C020`，648000 B）+ TCB 池（PA `0x4_17D7D000`，176128 B），约 0.8–3 秒。显示：
- SMU 已用 / 池 7471 MiB / 百分比 / 槽数 / 非安全·安全 / attr Top5；
- RTOS 账本：静态 124.7 + 固定缓冲 182.3 + SMU 动态 ≈ 2.05 GiB 量级；任务栈实时占用与最高任务；
- Linux RAM（134 MiB 内存区，独立于 RTOS/SMU）。

> 口径：SMU 是 RTOS 的 `smuc` buffer 分配器，不是独立处理器；“账本空闲”不等于 Linux 可读空闲（`0x48` 受低 2 GiB 窗口限制）；RTOS 账本为已证实区域合计，不是单一 OS 计数器。详见 [文档/smu-rtos-memory-20261217.md](文档/smu-rtos-memory-20261217.md)。

### 5. 日志回放 / SD 离线记录
自动保存的实时/任务/任务连续/高频 CSV 回放；支持从 SD 卡离线记录（方案 B）导入后回放。移除的旧功能：手动逐核记录条、模拟器记录入口/场景资源（v2.1 起）。

## 三、中文业务说明与证据等级

峰值 Top3 与任务表角色列共用 `taskBusinessHint`：
- 命名任务按子系统：对焦/AI、ISP 前端/后端/控制（Bayer 主控/通用/校准/统计、固定模式、HDR、LTM、TDNR、RSZ 等）、显示/取景 VIF、传感器、GPU/UI、音频、IPC、外设/中断/定时器、按键/串口/JPEG；
- 匿名 `TSK####` 只使用有证据的归属：**TSK1042=主事件循环（预览/拍摄状态机）**、**TSK1043=raw 文件 worker（DNG/CameraIFD）**、**TSK1173/2253/4307=PBLM 归约任务1/2/3（AF 相位检测）**、**TSK4285=图形/显示主任务（postboot1）**、**TSK4304=菜单/UI（待证）**、**TSK2055=传感器 IMS 串行任务**、**TSK4298=镜像加载/更新（待证）**、**TSK1119=HJ Shell（自建）**；其余统一「其他匿名任务（待证）」。
- 依据与边界（含 443-S5M2X_V27 交付包核对、443 指出匿名任务不在 127 模板表、236-b“子系统”列实为 TID+155、577 的 next-array 勘误）：见 [文档/task-identity-443-20261217.md](文档/task-identity-443-20261217.md)。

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
│                           upload_elf.py、analyze_logs.py、make_load_chart.swift、make_task_core_chart.swift
├── 软件/                   CamTop.app、CamTop-Mac.zip
├── 文档/                   SMU/RTOS 内存、性能影响分析、443 任务身份核对 等
└── 预览/                   真实采样图表、采样页、逐核任务图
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

`readmem.elf` 同时被 App 上传到相机 `/tmp/readmem`（只读 `/dev/exmem`）；`mem` 模式在相机内扫描 SMU 表 + TCB 池，只回一行汇总（+ 各核 Top3）。

**测试**

`Tests.swift` 为开发期回归套件（解析、CSV 往返、渲染、PTY 模拟等）；其中部分用例依赖**未随公开包发布**的本地夹具（`sd-fixture`、`smu-fixture` 与模拟器 TCB dump）。公开包不包含这些二进制 dump；应用构建与运行不依赖 `Tests.swift`。完整测试在内部研究仓库运行。

## 五、安全边界与限制

- 只读：不写相机 RAM/NAND/固件/loader/RTOS 代码；不写 SD 卡；不触发 PLAY+半快门；不 kill `usbd`/`ua`。
- `readmem mem` 仅读取低 2 GiB 内的 SMU 账本与 TCB 池；不读取分配的 buffer 内容。
- 相机端 `readmem.elf`/`camrec.elf` 会在 `/tmp` 写入临时工具与 `.camtop_tcbprev.bin` 状态（tmpfs，非持久化；不落 NAND/SD）。
- SMU 已用量随相机模式变化（实测静置约 1.8 GiB，重负载瞬间曾达 ~4.0 GB）；必须在采样中连续观察。
- 采样率受串口往返限制；界面显示实际 ≈Hz。峰值 Top3 为约 200 ms 窗口的 TCB 计数器差值，idle 与多核 GPU 任务不计入单核 Top3。
- 业务标签中「待证」为推断；不能将本工具数据当作厂商官方口径。

## 六、文档与预览

- [文档/smu-rtos-memory-20261217.md](文档/smu-rtos-memory-20261217.md)：SMU 1000 槽表、RTOS 账本与任务栈实时快照
- [文档/perf-impact-analysis-20261217.md](文档/perf-impact-analysis-20261217.md)：134 窗口任务回归（谁在拉高 CPU）
- [文档/task-identity-443-20261217.md](文档/task-identity-443-20261217.md)：443 交付包对匿名 TSK 业务归属的核对记录
- 预览：[真实采样图表（含峰值 Top3 中文业务）](预览/freq-chart-real-top3-cn-20261217.png)、[采样页](预览/sampler-page.png)、[逐核任务](预览/core-task-breakdown.png)

## 七、许可

代码：**MIT**；文档：**CC BY-NC 4.0**（与仓库根 [LICENSE](../LICENSE) 一致）。仅供研究学习，不提供任何担保；按本工具操作相机产生的风险由使用者自行承担。

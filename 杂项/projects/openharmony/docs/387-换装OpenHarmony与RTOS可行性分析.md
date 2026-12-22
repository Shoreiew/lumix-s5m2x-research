# 387 — 换装 OpenHarmony + RTOS 的可行性分析

> 对象：Panasonic LUMIX DC-S5M2X（Socionext SC2006B / Milbeaut M20V，4×Cortex-A53，8 GiB LPDDR4X，IMX410）。
> 日期：2026-12-05。性质：**只读分析**；未连接相机、未改任何源码、未写 flash、未上传。
> 证据分级：◆ 本项目已直证｜◇ 合理推断｜○ 未验证。
> 合规：不含密钥本体与指纹、序列号、公网地址、账号口令；不涉及项目范围外机型。

---

## ① 一句话结论

**T0/T1 在 demo 意义上都能让 OpenHarmony 在这台相机上跑起来，但都做不出"用 OpenHarmony 替代现役栈"的产品：T0 缺相机后端（30–60 人月），T1 缺 SoC 驱动与显示通道（40–80 人月，Wi-Fi 无解）；T2/T3 首先缺的是源码、文档和签名私钥，然后才是工作量。**

> **最终判定（2026-12-05，按项目决策口径追加）**：若目标是"把整机系统栈换成 OpenHarmony + RTOS"，答案是**完全没有可能**。不是工期/难度问题，而是没有入口：T2/T3 缺文档、源码与签名私钥；T0/T1 只是"OH 旁路跑起来"的 demo；T1′ 保留 4.19 内核与闭源模块、重写 `psm`，本质是"换用户态 + 重写相机后端"，不是换 OS，成本也高于维持现役栈。下面的分级表只用于说明"不可能"卡在哪一级，**不作为可立项路线**。

> 分级依据：◆ 启动链、内存布局、进程/任务清单、寄存器与镜像事实；◇ 工期与"能否绕过"的判断；○ BootROM 对 loader1 的验签、OH 在本机的实际资源占用、warm boot 的可重复性。

| 级别 | 改动面 | 必须重写什么 | 关键阻塞 | 现实工作量 | 风险 / 回滚 |
|---|---|---|---|---|---|
| **T0** 只换用户态 | rootfs0/1（program #5/#6，3.5+19.2 MB）；可能要重编内核（config/HDF 补丁） | `psm` 后端、`dfs`/`usbd`/`link`/`lvdp`/`picm`/`rtsp`/`rtp`/`rtmp`、PTP/HTTP/WebUI、OH 相机 HDI 桥 | 4.19.124 无 HDF/binder 配置；Linux 无显示/输入；标准系统镜像装不下；`psm` 无等价物 | 无头 demo 6–12 人月；功能对等 30–60 人月 | 中：`program` #5/#6 可盲刷回滚（需 policy=1）；写坏头=砖 |
| **T1** 换 Linux 内核 | U-Boot(#2)/kernel(#3)/DTB(#4)/rootfs(#5/#6)；RTOS 不动 | SC2006B 平台驱动（clock/pinctrl/USI UART/SDHCI/dwc3/ICC/slram/NoC）、HDF 补丁、OH BSP、相机 HDI | 无主线 SoC 支持；`sdd.ko` 459,896 B、`wlan.ko` 7.2 MB 仅 4.19；Linux 无显示通道（相机 UI 仍归 RTOS）；镜像装不下 | 40–80 人月（不含 Wi-Fi）；Wi-Fi 无解 | 中高：同上可回滚（需 policy=1）；改分区/引导链可能毁更新器 |
| **T2** 换 RTOS 三核 | `rtos.bin`(program #0)、`compress_pr`、`postboot1/3/5` | T-Kernel 移植 + IEFW + ISP/CE/VOU/DEC/VCL 驱动 + 相机应用 5.5–6.3 万函数 + 传感器/镜头/AF + 电源时钟 | 无文档/无源码；T-Kernel 库式内核无 syscall ABI；实时性；181 张表 | 125–500 人年 | 极高：`program` #0/`compress_pr` 坏=无通道 |
| **T3** 整机换 | loader1/bootmon、program 表、安全启动、UPD、eep | BootROM 信任链、DDR 训练、loader、OS 镜像、更新器；外加 T2 | BootROM 验签（若启用）需松下私钥/eFuse；无 ROM dump；NAND 布局/FTL | 不可立项 | 永久砖 |

> **T1 的降级变体 T1′**：用 OH 的 linux-4.19 公共内核基线 + HDF 补丁，保留 `sdd.ko`/`wlan.ko`，内核/BSP 部分从 15–30 人月降到 8–15 人月（◇）；但 `psm`/`dfs`/`usbd`/`link` 的用户态重写仍要 25–50 人月，合计 35–65 人月。好处是 Wi-Fi 硬件还能用（4.19 驱动可加载），代价是 4.19 不在 OH 主线、安全更新窗口有限。

**判定**：T0 ⚠️ 只能做旁路验证，要产品化须重写相机后端（30–60 人月）；T1 ⚠️ 技术上有 demo 路径，但按"换装"口径不成立（T1′ 只是换用户态）；T2 ❌ 不可行；T3 ❌ 不可行。

四级是**嵌套**关系：T1 含 T0，T2 含 T1，T3 含 T2。真正决定可行性的不是"写多少代码"，而是三把锁：**① 无文档的影像硬块（T2 锁）；② 只有 4.19 二进制、没有主线支持的 SoC 驱动（T1 锁）；③ BootROM 信任链与不可恢复的前三级（T3 锁）**。T0 没有硬锁，但它不是"换个桌面"，是"用 OH 重写相机后端"。

---

## ② 现役系统详细清单

| 级 | 实体 / 位置 | 运行环境 | 谁验谁、谁跳谁 | 关键事实 |
|---|---|---|---|---|
| 0 | Mask Boot ROM `0x08000000–0x08020000` | SoC 掩膜 | 采样 MDR `0x15150000`（零售 `0x70000007`→NAND，◇）；若 secure boot 使能，ECDSA-P256 验第一级（◇） | 从 NAND block0 读 loader1 128 KiB，跳 `0x08200000` |
| 1 | loader1 / EL3 boot monitor（NAND block0，131,072 B；运行在 `0x08200000`，monitor 本体 84,144 B） | EL3，裸 ARM64 | 未见验签（◇）；读失败即 `b .`，无重试 | DDR 训练（PHY 0x902 寄存器）；读 program 表（2 KiB）；只加载 RTOS 与 compress_pr |
| 2 | RTOS `rtos.bin`（1,726,976 B @`0x40F926000`） | CPU0–2，T-Kernel | 由 loader1 加载 | LZ4 解压 compress_pr 到 `0x41CA36000`；310 TSK / 508 TCB / 48 IPCU 任务；.bss 54.92 MiB @`0x41464EE20` |
| 3 | compress_pr（36,160,000 B @`0x41CA36000`） | RTOS 上的相机应用 | 五个 loader 读 program #2–#6 → U-Boot/kernel/DTB/rootfs；`PSCI CPU_ON(3)` 启 core3 | 相机应用 + UI + 五个 loader + 盲刷更新器 + ICC 客户端；5.5–6.3 万函数、位置相关 |
| 4 | U-Boot（309,248 B @`0x400180000`） | core3 非安全态 | env=nowhere，`bootcmd` 编译期固定；unzip `0x400200000`→`0x403700000`；`booti` + DTB `0x401290000` | 未见验签（◇）；只做引导 |
| 5 | Linux 4.19.124（CPU3，160 MiB 窗口 @`0x403700000`） | 单核，PREEMPT_NONE，4 KiB 页 | `root=/dev/mtdblock0`（slram0/1 把 compress_pr 预载到 DRAM 的两个 squashfs 伪装成 MTD）；未见 dm-verity（◇） | MemTotal 131.5 MiB；仅 5 个中断源；16 常驻进程；无 DRM/V4L2/ASoC |
| 6 | 用户态 19 个二进制（16 常驻 + 3 按需） | Linux | — | `psm`（692,328 B）、`dfs`（481,832 B）、`link`、`lvdp`、`picm`、`frameio`、`usbd`、`rtsp`、`bt`、`rtmp`、`rtp`、`nwa`、`linuxutil`、`nws`、`uha`、`net` + 按需 `ua`/`ua_p2`/`ptpip` |
| 7 | postboot1/3/5（6.5 / 8.3 / 1.8 MB） | RTOS 覆盖模块 | 由 compress_pr 加载 | AVP/OSD/GUI/ISP API、VCL 编解码/封装、netapl/dumpreg；`postboot5` 有 `dumpreg_isp` |

**启动链的一条关键更正**（◆ 329）：任务书把链概括为 loader1→bootmon→U-Boot；按逐指令复核，`bootmon` 就是 `0x08200000` 的 EL3 monitor（loader1 的 84,144 B 本体），而 **U-Boot 之前还有 RTOS→compress_pr 两级**：loader1 只读 RTOS 与 compress_pr，U-Boot/kernel/DTB/rootfs 由 compress_pr 的五个 loader 从 program 表读出，U-Boot 只做 unzip + `booti`。因此 **T1 的写入面落在 program #2–#6，正好是盲刷可恢复区；T2 的写入面是 program #0 与 compress_pr，正好是不可恢复区**。这条边界决定了后面所有风险判断。

> **验签口径**：任务书说的"启动链验签 = ECDSA-P256"，在本项目证据里可直证的是**更新链**（UPD/盲刷的 ECDSA-P256 + K32，◆ 335）；**BootROM 对 loader1 是否验签仍未决**（loader1 头没有签名槽，298/299 倾向"不验"，◇/○）。`eep_fix+0x1801A` 的 policy 旁路也在更新引擎的验签函数里（◆ 338），不在 loader1；loader1 自身未见验签代码。这不是细节：若 BootROM 不验，T3 的锁是"不可恢复写入 + DDR 训练"；若验，T3 的锁是"松下私钥"，性质完全不同。

**物理内存骨架**（◆）：`0x400180000` U-Boot｜`0x400200000` gzip 内核｜`0x401290000` DTB｜`0x403700000` Linux 160 MiB 窗口｜`0x40F926000` RTOS｜`0x41464EE20–0x417D3A5F0` RTOS .bss｜`0x41CA36000` compress_pr｜`0x4AC000000` IPC 描述块｜`0x4ACF08000` 音频 1.5 MiB｜`0x4C27E0000` 视频帧环 180 MiB。物理 8 GiB 只放行 6 GiB，上半 2 GiB 为 0/F 假值（◆/◇）。

**分工一句话**：RTOS 管"光、机、电、码"（传感器/CE/ISP/显示/编码/音频/电源），Linux 管"网、存、USB"（Wi-Fi、TCP/IP、SD、PTP），compress_pr 管"相机业务与 UI"。Linux 空闲 99.5%、只用 1 核 + 160 MiB 窗口（◆ 250）；它不是相机主控，是协处理器。这解释了为什么"换掉 Linux"对成像没有性能收益，也解释了为什么 T0/T1 换掉的是相机最不关键的那一层。

**调度器/内核**：loader1 与 U-Boot 是裸机；RTOS 是 T-Kernel（优先级抢占、库式内核、无 syscall 门，◆ 136/212）；Linux 是 4.19.124 + `PREEMPT_NONE` + CFS（◆ 配置），没有 RT 进程；compress_pr 作为 T-Kernel 任务运行。四核里 core0–2 归 RTOS、core3 归 Linux，且 core3 是 compress_pr 用 `PSCI CPU_ON(3)` 拉起的——**Linux 的"存在"由 RTOS 决定**，这是 T1 不能绕过的前提。

**关键外设**：NAND `0x19800000`、SDHCI `0x19820000`、UART7 `0x0E700000`、GIC `0x0D000000`、IPCU `0x0C851000`、DISP `0x16480000`（3 通道 ×0x4000）、CE LVDS 面积 `0x16000C54/58`、镜头 CSIO8 `0x0DE00000`。

**无文档模块**：ISP（B2B/B2R/IPU/CNR/RSZ/LTM/TDNR/3DNR）、CE（4 通道 LVDS + SRO/STAT）、VOU/DISP（仅部分解码）、DECOMP、编码器（VCL/RCP）、传感器 181 条 `{reg,val}` 表（13×181+1×130）、镜头/AF/PDAF、电源/时钟树、DDR PHY 训练。

---

## ③ OpenHarmony 侧事实（已联网核实）

- **版本**：最新正式版 **OpenHarmony 7.0 Release（2026-08-22，API 26）**；6.1 Release（2026-03-08，其后有 6.1 LTS）；6.0（2025-09-06）；5.1（2025-04-30）（[release-notes](https://github.com/openharmony/docs/tree/master/zh-cn/release-notes)、[v7.0](https://github.com/openharmony-rs/openharmony-docs/blob/e42bd18a89ff75e48e3effdf3d58748376c2caec/zh-cn/release-notes/OpenHarmony-v7.0-release.md)）。
- **内核**：Linux 公共基线 **4.19 / 5.10 / 6.6**（回合 CVE + OH 特性 + 板级 HDF 补丁）；LiteOS-A 用于小型/标准系统，LiteOS-M 用于轻量系统（[内核子系统](https://gitee.com/openharmony/docs/blob/master/zh-cn/readme/%E5%86%85%E6%A0%B8%E5%AD%90%E7%B3%BB%E7%BB%9F.md)）。
- **ARM64/A53**：支持 `target_cpu=arm64`；A53 属 ARMv8-A，指令集层面没有障碍，但 OH 官方板覆盖 ARMv7（Hi3516DV300）与 ARM64（RK3568、P7885 等，多为 A55/A72/A76），**单核 A53 + 无 GPU 是性能问题，不是支持问题**；移植社区已有树莓派 4B、香橙派 5 Plus（RK3588）、小米 6、x86_general 等 ARM64/x86 先例（[移植社区](https://atomgit.com/org/ohos-porting-communities/)）。
- **最小系统"三大件"**：**串口 console、GIC 中断控制器、arch timer** 是内核起跑与调度的前提；**存储**（system/vendor 分区 + by-name）是 init 挂载的前提；**显示**（HDF panel + RenderService）是 UI 的前提。这几项在本机分别对应：UART7 零售 DTB disabled、GIC 在 `0x0D000000`、timer 走架构定时器、NAND 264 MiB、显示归 RTOS——**没有一项是"现成可用"**。
- **标准系统启动流程**：标准系统参考内存下限 **128 MiB**、面向 Cortex-A；启动需 bootloader 加载 `boot.img`（内核+ramdisk），再挂 `system.img`/`vendor.img`；cmdline 传 `default_boot_device` 与 required fstab，init/ueventd/samgr/foundation/appspawn 依次起（[整机启动流程](https://atomgit.com/openharmony/docs/blob/acf12379693ff06ec25f6f3eac47aaa9e14aacf1/zh-cn/device-dev/subsystems/subsys-boot-deviceboot.md)、[系统类型](https://developer.huawei.com/consumer/cn/forum/topic/0204729778972140718)）。
- **BSP 面**：`vendor/<厂商>/<产品>/config.json`（type/target_cpu/subsystems）+ `device/<SoC>` 的构建脚本、内核补丁、defconfig + HDF 驱动（LCD panel、触摸、WLAN、Camera V4L2）+ `init.{hardware}.cfg` + `device_info.hcs`；内核必须合入 HDF 补丁（[标准系统移植指南](https://cloud.tencent.cn/developer/article/2534378)）。
- **相机/显示**：HDF Camera 以 **V4L2** 为下层；图形走 RenderService，可 GPU 合成也可软件合成，但标准系统的交互/动效以 3D GPU 与硬件合成为目标（[RK3568 移植案例](https://cloud.tencent.com.cn/developer/article/2535606)）。

**三种形态与本案的对应**：

| 形态 | 内核 | 参考内存 | 能力 | 对本案 |
|---|---|---|---|---|
| 轻量系统 | LiteOS-M | 128 KiB 级 | 无应用框架 | 不可能承载相机 |
| 小型系统 | LiteOS-A 或 Linux | ≥1 MiB | 基础服务，无完整应用框架 | 可裁剪，但没有 ArkUI/相机 HDI |
| 标准系统 | Linux 4.19/5.10/6.6 | **≥128 MiB** | ArkUI + 相机 HDI + 完整应用框架 | 唯一能承载 ArkUI/相机 HDI 的形态，也是装不下的形态 |

**移植到新 SoC 的最小 BSP 清单**（缺一项就起不到"标准系统"）：

1. **bootloader**：能加载 `boot.img`（内核+ramdisk）并传 `cmdline`（现 U-Boot 可改，但 env 编译期、仅 309 KB）；
2. **内核**：OH common kernel + `hdf.patch` + 板级 patch（SC2006B 无主线支持，4.19 驱动多为厂商私有）；
3. **存储**：`system`/`vendor` 分区 + `uevent`/`by-name` 节点（现 NAND 264 MiB、program 容器 46.9 MB）；
4. **显示**：HDF panel + RenderService 后端（现 Linux 无 DRM/fb，显示归 RTOS）；
5. **输入**：HDF input（现触摸/按键不在 Linux）；
6. **相机**：HDF camera + V4L2（现无 V4L2，ISP 输出在 RTOS 私有内存）；
7. **网络**：HDF WLAN + 协议栈（现 `wlan.ko` 仅 4.19 ABI）；
8. **调试**：串口 + hdc（现 UART7 在零售 DTB 里 disabled）。

**一句话**：OH 的移植模型默认"有公开 TRM、有可复用驱动、有显示/存储/网络子系统"的 SoC；SC2006B 三条都不满足。移植社区的先例（树莓派、香橙派、小米 6）共同点是"SoC 有公开文档/主线支持/GPU 驱动"，**"有先例"不等于"这个 SoC 能照抄"**。

---

## ④ 逐项阻塞分析

| 阻塞项 | 事实 | 卡住 | 能否绕过 | 证据 |
|---|---|---|---|---|
| 安全启动验签 | UPD/组件验签 ECDSA-P256 + K32；`eep_fix+0x1801A` 的 policy=1 可跳过；BootROM 是否验 loader1 仍分歧 | T3；T2 的"官方包"路线 | 只能走 policy=1 后门，不是产品能力 | ◆（更新链）/◇○（BootROM） |
| AES-128-CBC ×5 | 密钥在本地，可解包/重打包 | 不卡运行；卡"可发布升级包" | 本地重打包；不能外传 | ◆ |
| ISP/CE/VOU/编码器 | 全在 RTOS；只有块名/部分寄存器，无 TRM、无源码 | T2 | 无 | ◆ |
| 传感器 181 表 + h/v | 13×181+1×130 条 `{reg,val}`；几何在 SDM 24×0xC0；CE 只能裁窗、不能补 | T2 | 无 | ◆ |
| 镜头/AF/PDAF | 镜头走 CSIO8 串行；AF 门控/AF 执行器在 compress_pr；PDAF 依赖 h=1 | T2 | 复用 compress_pr 才可能 | ◆/◇ |
| 电源/时钟/DDR | DDR 训练在 loader1（0x902 寄存器）；时钟树未全解 | T3；T2 | 保留 loader1 则不卡 T1 | ◆/○ |
| T-Kernel 专有服务 | 库式内核、无 syscall 门；310 TSK + 508 TCB + IEFW + 48 IPCU 任务；998 条中断/设备名册 | T2 | 理论可写 T-Kernel API 兼容层，工作量≈重写 | ◆ |
| Linux 闭源模块 | `sdd.ko` 459,896 B、`wlan.ko` 7.2 MB，仅 4.19 ABI | T1（6.6） | T1′ 用 4.19 公共内核 | ◆ |
| Linux 无显示/输入 | 无 DRM/fb；UI 在 RTOS 的 DISP/HDMI；Linux 侧无输入子系统（按键事件只经 `nwa` 旁路） | T0/T1 的 OH UI | 只能无头 | ◆/◇ |
| 容量 | MemTotal 131.5 MiB、rootfs 22.7 MB、program 46.9 MB、NAND 264 MiB；OH 官方 ROM 包 3.7–5.2 GB | T0/T1 | 裁到 small 级（就不是标准系统） | ◆/◇ |

**会改变结论的四个变量**：

1. **拿到 SC2006B TRM / ISP 编程手册**：T2 从"不可行"变成"十年工程"，但仍受 T-Kernel 与不可恢复写入约束；
2. **拿到 QCA `qcacld` 源码或换 FullMAC**：T1 的 Wi-Fi 解锁，工期仍要 12–24 人月；
3. **产品砍掉 Wi-Fi/USB/HDMI 预览**：T1′ 可立项，但 `psm` 后端仍要 30–60 人月重写；
4. **U-Boot SD 救援 + 盲刷子范围写入验证通过**：T0/T1 从"单程票"变"可试错"，这是唯一能靠工程手段降低风险的一条。

反过来，三个"看起来能绕"的其实绕不过：**用服务模式常驻**（4 分钟自动关机、0x9B 只有 570 B/s）；**用 warm boot 当持久化**（数小时窗口、不能软件强制）；**用 policy=1 当产品方案**（改 EEPROM 的后门，不是可交付的安全模型）。

**T2 的工作量在哪里**：125–500 人年不是"写驱动"，是"重建整台相机的实时控制面"——310 个任务的对象/优先级/栈、48 个 IPCU 通道的协议、ISP 每帧的寄存器序列、CE 的 4 通道裁窗、VCL 的码控、传感器 181 表的时序，全部没有文档。即使拿到 TRM，也要逐块做"寄存器级等价"验证；项目已直证 13 版固件核心参数逐字节冻结（◆），说明这套管线是"调出来的"、不是"写出来的"（◇）。

---

## ⑤ 开发可能性：只做到 T0 / T1 能做什么

| # | 能力 | 做到什么程度 | 不破坏原厂功能？ |
|---|---|---|---|
| 1 | OH 标准系统"无头"最小集（init/samgr/hdc/hilog）跑在 Linux 核上，串口可登录 | 需内核补 HDF/binder 配置；只做 demo | ⚠️ 仅"旁路启动"可；替换 rootfs 就丢 `psm` |
| 2 | OH DFX（hilog/faultlog/hidumper/trace）接管 Linux 侧日志与故障转储 | 增量添加，不动原厂二进制 | ✅ 可（需 rootfs/内核小改） |
| 3 | hdc 调试/文件通道（Wi-Fi 或 USB） | USB gadget 被 `usbd` 占用；Wi-Fi 可（T0 保留 `wlan.ko`） | ✅ 可（只增不改） |
| 4 | ArkUI 控制面板 | **不可**：Linux 无显示/输入，DISP 在 RTOS | ❌ |
| 5 | OH Camera HDI/HDF 桥接 ICC，向上暴露拍照/参数控制 | 控制面可试；预览/视频流不可（无 V4L2、无 ISP→Linux 通道） | ⚠️ 控制面可，影像面不可 |
| 6 | OH XTS/测试框架做 BSP 回归（串口、存储、ICC） | 可 | ✅ 可 |
| 7 | OH 作为 SD/DRAM 上的"救援诊断系统"：从 U-Boot 起，读 RTOS 内存、dump、校验固件 | 依赖 U-Boot 改造 + OH BSP（串口/存储） | ✅ 可（不写 NAND 的 Z 路/SD 路） |
| 8 | 用 OH 网络服务替代 lighttpd/cam.fcgi | 后端仍是 `psm`，收益低 | ⚠️ 可但不划算 |

> 还有一条**零风险**的 OH 落地形态：OH 手机/平板作为相机的外部控制器（USB PTP：AF 点、OneShot、直播取帧）。项目已在 Mac 侧验证协议，OH 侧只需用 `@ohos.usbManager` 重写；完全不碰机身固件。它不属于 T0/T1，但可能是"让 OH 进这个产品"最先能交付的东西（◇）。

**把账算清**：上面 8 项里，真正"不破坏原厂功能"的只有 2、3、6、7（DFX、hdc、XTS、救援诊断），它们都不替代相机栈，只是"在旁边加一个 OH"。要做"替代"，T0 必须重写 `psm` 后端（692 KB 闭源 C，依赖 expat/curl/TLS/多进程，30–60 人月），T1 还要再加 SoC BSP 与 HDF（40–80 人月）。**换 OS 的初衷通常是省成本/提安全，但这两个数字正好相反**——除非产品需求不是"省成本"，而是"必须用 OH"。

> **别混淆"谁的 UI"**：T1/T1′ 丢的是 **OH 自己的 UI**，不是相机的 UI——取景、菜单、回放仍由 RTOS 的 DISP/VOU 驱动；所以"OH 无头"不等于"相机无屏"。这也意味着 OH 即使跑起来，用户也看不见它——除非重写一条 Linux→DISP 的显示通道（现无 DRM/fb，需把 RTOS 的 DISP 控制面暴露给 Linux，工作量另计，○）。

**如果非要在"不可能"里找一条最不坏的形态**，是 T1′：相机 UI 仍留在 RTOS，只把 Linux 侧换成 OH（4.19 公共内核 + HDF），把 `psm`/`dfs`/`usbd`/`link` 重写成 OH 服务，产品对外仍是原相机。它只能算"国产化底座"故事里唯一自洽的版本，**不是"换装"**；成本 35–65 人月，仍高于维持现役栈。若产品还要求 OH 自己出 UI，则要额外解决显示通道，回到 T1 的死结（现无 DRM/fb，需把 RTOS 的 DISP 控制面暴露给 Linux，工作量另计，○）。

---

## ⑥ 三个最先该做的验证实验（全部零 NAND 写或可回滚）

| # | 实验 | 目的 | 方法 | 成本 | 判据 | 失败含义 |
|---|---|---|---|---|---|---|
| E1 | 模拟器上"外挂 OH 用户态" | 判定 T0 的内核特性缺口 | 现有 4.19.124 内核 + OH initramfs（`rdinit=/init`），UART 抓日志；不替换 rootfs | 1–2 周 | init/samgr 起来、hdc 可用 | 缺 binder/ashmem/HDF → T0 必须改内核，升级为 T1 风险 |
| E2 | 模拟器上"OH 6.6 内核裸启动" | 判定 T1 的 SoC 支持缺口 | 最小 DTB（GIC/timer/memory/UART，UART 用模拟器现有 USI 模型或 earlycon）+ OH 6.6 内核 + busybox init；逐项加驱动 | 2–3 周 | 内核到 init、串口有输出 | 连 console 都没有 → 先补 USI UART/clock/NoC，T1 工期再上一档 |
| E3 | 真机 EL3 DRAM 补丁 + warm boot 启动 OH initramfs | 判定"不写 NAND 换 Linux 载荷"是否成立 | 服务模式把 OH initramfs 写 DRAM；EL3 stub 改 U-Boot 的 bootcmd/DTB；物理开关 warm boot；canary 验证 | 3–5 周 | OH init 在真机串口出现；拔电池回原厂 | warm boot 不成立/补丁丢 → 只能走 `program` 写入（风险升一级） |

> E3 的前置：EL3 写 DRAM 的 W0 写-proof 必须先过；warm boot 只有数小时窗口且不能软件强制（◆/◇）。

**顺序不能反**：E1 先排除"OH 用户态根本跑不起来"；E2 再排除"OH 内核根本起不来"；E3 最后才上真机。E1/E2 都在 209 的模拟器上做（`s5m2` 模型已 7/7 稳定起到首屏，◆），零风险；E3 只写 DRAM，拔电池即回原厂。三个实验都**不**证明"影像管线能用 OH 重写"——那是 T2，不在可实验范围；也**不**证明"OH 标准系统装得下"——那是容量账，只能在 E1/E2 里顺带量。

**判据要可复现**：每个实验都要留下"串口日志 + 二进制/内存快照 + 一份 diff"，否则"起来了"只是目视。模拟器实验还要固定 QEMU 版本与机器模型 hash（209 现为 QEMU 9.2.4 + `s5m2`，◆），避免"上次能起、这次不能"的环境漂移。

---

## ⑦ 明确写不出来的部分

1. **OH 标准系统在 131.5 MiB / 单 A53 / 无 GPU 下的真实内存与启动时间**：只有官方 128 MiB 下限与 RK3568 经验，没有本机实测（○）。
2. **4.19.124 内核源码的完整性与可构建性、哪些驱动是二进制**：`sdd.ko`/`wlan.ko` 已确认闭源；`iccdrv` 等是否可从 GPL 源重建未核对（○）。
3. **Linux 能否访问 ISP 输出/视频帧环 `0x4C27E0000`**：只见 `lvdp` 用 `/dev/exmem` 共享内存，未见视频环映射（○）。
4. **`PSCI CPU_ON(3)` 的语义**：能否把 core3 交给非 U-Boot 镜像、warm boot 后是重启还是 `ALREADY_ON`（○）。
5. **U-Boot 能否加载 ramdisk/OH `boot.img`**：309 KB、env=nowhere、bootcmd 编译期；源码在盘上但可复现构建未验证（○）。
6. **NAND 剩余空间与 OH 镜像能否装下**：只有 program 46.9 MB、整片 264 MiB 的量级账，没有精确分区/空闲块账本（○）。
7. **T-Kernel 运行时对象语义**（310 TSK/48 IPCU 任务的实际调度与 IPC 协议）：需 55 MiB dump 解析（○）。
8. **ISP/CE/VOU/DEC/VCL 寄存器语义与 181 表逐条含义**：需 TRM 或大量真机实验；目前只解了 DISP 一部分（○）。
9. **policy=1 的盲刷是否接受任意子范围/非官方镜像**：只有静态调用链，无真机写入验证（○）。
10. **法务/许可**：T-Kernel、QCA 驱动、松下闭源二进制的再分发，需法务确认，不是技术问题（○）。

**能判到什么程度**：现在能判"T2/T3 不可行、T0/T1 有条件可行"，不能判"T1 具体几个月"。所有工期都是量级（人月/人年），不是承诺；把量级当承诺，是这个题目最容易犯的错。真正要立项，先做第 ⑥ 节的 E1/E2，再拿 E3 的结果去校准 T1 的工期。

---

*387 完。本文所有"能/不能"均给出证据边界；未把推断写成实测。*

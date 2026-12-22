# 生态与外部参考：从零写 RTOS 有没有必要真的从零

> OH-L2 调研报告（research 系列 4/4）。建立：2026-12-07。方法：web 检索 + 关键源码/文档原文核对。
> 口径沿用项目约定：◆=实测/反汇编证实，◇=高置信推断，○=未闭环；本地报告引用一律带路径
> （本目录 439/440/441 与 `<workdir>\analysis\` 下同号报告无关）。
> 检索日期均为 2026-12-07；"零命中"均指当日 web 检索（含站点限定变体）无相关结果。

---

## 结论摘要

**"从零写 RTOS"是伪命题。真实需要写的只是一个 S-EL1 stub（几百~几千行），不是完整 RTOS**：
- T-Kernel 内核核心开源可合法复用（T-License 2.x 明确允许闭源修改），但**官方只有 32 位 ARM 参考移植，
  没有任何公开的 ARMv8-A 64 位移植**——"自己编译 T-Kernel"实际等于自己写整个 M20V 平台层；
- Zephyr 的 A53/EL1 支持最成熟（多个真机板卡落地），但**全部假定 NS-EL1（TF-A/U-Boot/Jailhouse 之下）**，
  无一支持 Secure EL1；FreeRTOS 官方 CA53 端口源码证实**默认只支持 EL3 裸机**（CurrentEL 断言）；
- 最优复用路径排序：**① 黑盒保留原厂 rtos.bin（已验证，零工作量）→ ② 从零写极小 S-EL1 stub（可控性最高）
  → ③ 移植现成 RTOS / 自己移植 T-Kernel（工作量 ≥ stub，收益 ≈ 0，不推荐）**。
- M20V 有一个重量级公开先例：GoPro GP2（HERO10/11）就是同一颗 Milbeaut M20V，启动结构与我们完全同构
  （EL3 bootloader + EL1 T-Kernel RTOS，"Linux on one core, RTOS t-Kernel on the other three"），
  且 GoPro 已按 GPL 公开其 Linux 4.19.124 源码——**M20V Linux 侧平台代码可公开获得，RTOS 侧无**。

整体置信：高置信（每条主结论都有网页/源码一手证据；"无公开 64 位 T-Kernel 移植"为两轮反向检索无反例的否定性结论，标 ◇）。

---

## ① T-Kernel 的开源状态

### 1.1 源码可得性【网页一手，确定】

| 项目 | 事实 | 来源 |
|---|---|---|
| T-Engine Forum → TRON Forum | 2015-03-24 公告改名（原 tron.org 站点延续） | https://www.tron.org/blog/2023/09/post-1767 页内新闻列表 |
| T-Kernel 2.0 源码 | GitHub `tron-forum/tkernel_2`，v2.02.00（2015 年发布版，2022-04 上传 GitHub，单 commit，34 star），T-License 2.2 | https://github.com/tron-forum/tkernel_2 |
| 官方参考移植范围 | 仓库 `kernel/sysdepend` 下**只有** `cpu/em1d` 与 `device/tef_em1d` 两个目录（T-Engine 参考板 EM1D，32 位 ARM 系）；`driver/`、`bin/` 也只有 `tef_em1d` | https://github.com/tron-forum/tkernel_2/tree/master/kernel/sysdepend |
| μT-Kernel 3.0 源码 | GitHub `tron-forum/mtkernel_3`，官方版 3.00.06（2022-10-17 起）；规格兼容 IEEE 2050-2018 | https://www.tron.org/blog/2023/09/post-1767 |
| μT-Kernel 3.0 BSP 覆盖 | 仅 MCU 级：STM32L476、STM32H723、RX65N、RP2040（`tron-forum/mtk3_bsp`）——**无任何 Cortex-A 64 位板** | 同上 |
| SMP T-Kernel | 存在 SMP T-Kernel Source Code Ver.1.00.01（T-License 2.0）官方下载 | https://www.tron.org/download/index.php?route=product/product&path=25_28&product_id=104&language=en |

**反向检索（假设"存在公开 64 位 T-Kernel/ARMv8 移植"为假，专门搜反例）**：
两轮检索（"T-Kernel ARM64 Cortex-A53 port 64-bit source code"、"T-Kernel AArch64 64-bit ARMv8 port"）
均无相关命中 → ◇ **不存在公开的 64 位 ARMv8-A T-Kernel 移植**（否定性结论，以检索覆盖为限）。

### 1.2 T-License 2.0 条款【网页一手（官方全文），确定】

全文已核对（T-Engine Forum，2011-05-17 发布，https://www.tron.org/download/index.php?route=product/product&path=25_28&product_id=104&language=en ）：

- **Art. 3.2.6**：开发者可"有偿或无偿再分发其自行修改产生的 Derivative Work"，条件仅为
  ① 在 Traceability Service 注册修改版并取得 Distribution ucode，② 向下游提供本许可协议文本。
  **没有公开修改源码的义务**。
- **官方 FAQ 原文**（https://www.tron.org/download/index.php?route=information/information&information_id=57&language=en ）：
  "as T-License does not require users to disclose such source code, it was very popular in the embedded
  systems community"——T-License 的卖点就是允许厂商把 T-Kernel 移植改造后闭源出货。
- **Art. 3.6**：使用时需"标注使用了 T-Kernel"（logo/说明义务），论坛会员可申请豁免。
- **Art. 4**：版权与署名权（同一性保持权）不行使——允许任意修改。

### 1.3 对本项目的含义 ◇

- 原厂 `rtos.bin`（`OH-L2\README.md`：T-Kernel，跑在 S-EL1 的 3 个核）是**合法的闭源 T-Kernel 衍生**：
  Socionext 自己写了 M20V 平台层（MMU 页表、GIC、timer、SMP 启动、与 EL3 bootmon/loader1 的入口协议、
  MILBEAUT 容器打包），这一层**没有公开**。
- 我们若想"自己编译 T-Kernel 改造"：内核核心（调度、T-Service、驱动框架）可编译可改（T-License 允许，
  甚至允许闭源），但 M20V 平台层要 100% 自己写——而平台层恰恰是从零写 RTOS 时最难的部分
  （EL3 入口协议、TrustZone 约束、专有外设初始化）。
- 外部旁证：GoPro GP2（同 SoC 家族）的 RTOS 也是"Socionext 提供的 T-Kernel"（见 ③④），说明
  Socionext 把"T-Kernel + Milbeaut 中间件"作为标准交付件卖给相机厂，平台层逐代闭源维护。

---

## ② Zephyr / FreeRTOS / RT-Thread 对 ARMv8-A Cortex-A53 EL1 的支持现状

### 2.1 Zephyr：A53/NS-EL1 落地最充分【网页一手，确定】

- 官方 ARM64 板卡清单（https://docs.zephyrproject.org/latest/boards/arm64/index.html ）真机板含：
  **NXP i.MX8MM / i.MX8MN / i.MX8MP EVK（Cortex-A53）**、PHYTEC phyCORE-AM62x（Cortex-A53）、
  NXP i.MX93 EVK（A55）、Firefly ROC-RK3568-PC（A55）、Raspberry Pi 4B（A72）、R-CAR H3（A57）、
  Khadas Edge-V（RK3399/A72）、NXP LS1046A（A72）、Broadcom BCM958402M2（A72），
  虚拟板含 QEMU Cortex-A53、FVP Base RevC AEMv8A、Xen ARMv8。
- `qemu_cortex_a53` 官方文档（https://docs.zephyrproject.org/latest/boards/qemu/cortex_a53/doc/index.html ）：
  GIC-400/GIC v3、ARM architected timer、PL011、PSCI 0.2，SMP 2 核变体齐备。
- **i.MX8MP EVK（真机 A53）文档**（https://docs.zephyrproject.org/latest/boards/arm64/imx8mp_evk/doc/index.html ）
  支持特性表：GIC-v3、ARM TIMER、UART；启动方式两种：
  ① U-Boot `bootelf` 直接拉起 Zephyr（`Secondary CPU core 1 (MPID:0x1) is up`）；
  ② **Jailhouse hypervisor 的 inmate cell**（`jailhouse cell load 1 zephyr.bin -a 0xc0000000`）——
  即"Linux root cell + Zephyr 非 root cell"的 **Linux 与 RTOS 在同一 A53 集群上并存**的官方落地案例。
- 生态仍在投入 A-profile：Baylibre 2025 年把 Zephyr 带上 ARMv9-A Cortex-A320 并合入主线
  （PR #96852，https://baylibre.com/case-studies/enabling-zephyr-rtos-on-armv9-a-arm-cortex-a320 ）。
- **关键限定**：上述所有案例都是 **NS-EL1**（在 TF-A/U-Boot/Jailhouse 之下）；检索未见任何 Secure EL1
  运行 Zephyr 的官方或社区案例 ◇（否定性结论）。

### 2.2 FreeRTOS：官方 A53 端口存在，但 EL 层不匹配【网页一手（源码），确定】

- 官方内核仓库树内存在 `portable/GCC/ARM_CA53_64_BIT` 端口（MIT 许可）
  （https://github.com/FreeRTOS/FreeRTOS-Kernel/tree/d43062ba7862f6c354ca414b411958ce12a7187f/portable/GCC/ARM_CA53_64_BIT ），
  Xilinx Zynq UltraScale+ MPSoC（4×A53）有官方 demo 页
  （https://freertos.org/Documentation/02-Kernel/03-Supported-devices/04-Demos/Xilinx/RTOS-Xilinx-UltraScale_MPSoC_64-bit ，
  该页有 cookie 墙，正文未能抓取，存在性以检索结果与下述源码为准）。
- **port.c 原文证实（读自上述 pinned commit 的 raw 源码）**：
  ```c
  #if defined( GUEST )
      #define portEL1  ( ( StackType_t ) 0x04 )
      #define portINITIAL_PSTATE  ( portEL1 | portSP_EL0 )
  #else
      #define portEL3  ( ( StackType_t ) 0x0c )
      /* At the time of writing, the BSP only supports EL3. */
      #define portINITIAL_PSTATE  ( portEL3 | portSP_EL0 )
  #endif
  ```
  以及 `xPortStartScheduler()` 中 `configASSERT( ulAPSR == portEL3 )`、
  `#warning "Building for execution as a guest under XEN. THIS IS NOT A FULLY TESTED PATH."`——
  **官方端口默认 EL3 裸机，EL1 只是 Xen guest 的未完全测试路径；端口本身不管理 MMU 页表**。
- 即：FreeRTOS 反而"太低"（EL3 裸机、无 MMU），与我们需要"S-EL1、MMU 开、配合 EL3 固件"的形态都不匹配。

### 2.3 RT-Thread：有 AArch64 移植层，同为 NS-EL1【网页一手 + 检索快照】

- 内核树内 `libcpu/aarch64/{common, cortex-a}` 移植层存在
  （https://github.com/RT-Thread/rt-thread/tree/master/libcpu/aarch64 ）；
  Releases 页可见持续维护痕迹（"AArch64: Fix up MMU and linker warning"、"AARCH64: Fix kernel entry..."）
  （https://github.com/RT-Thread/rt-thread/releases ）。
- NXP 有官方移植指南应用笔记 AN13232（https://www.nxp.com/docs/en/application-note/AN13232.pdf ）。
- 同样未见 Secure EL1 案例 ◇；真机 BSP 以虚拟板/QEMU 为主，A53 真机案例少于 Zephyr（本轮未逐一核实，
  不作断言，见待证项）。

### 2.4 旁系参考【网页一手】

- NuttX：官方文档 `qemu-armv8a` 支持 ARMv8-A，"GICv2 and GICv3"（
  https://nuttx.apache.org/docs/12.8.0/platforms/arm64/qemu/boards/qemu-armv8a/index.html ）——
  另一个有 AArch64 层的 RTOS，同样 NS-EL1 形态。
- **S-EL1 位置上的开源事实标准不是 RTOS，而是 TEE**：OP-TEE 官方文档明确其
  "A secure privileged layer, executing at Arm secure PL-1 (v7-A) or EL-1 (v8-A) level"
  （https://optee.readthedocs.io/en/latest/general/about.html ）——即 OP-TEE 是"开源代码真跑在 S-EL1、
  自带 MMU/GIC/timer/SMC 处理"的现成实现。但它是完整 TEE（体量大）、且其 BL32 入口依赖标准
  TF-A SPD/ATTF 协议；本机 EL3 是专有 bootmon/loader1（`OH-L2\reports\439-安全世界身份与安全半区实测.md`：
  EL3 不可恢复、不可替换），标准协议对不上 → 即便借用 OP-TEE，也要写专有入口协议适配层 ◇。

### 2.5 小结

| 候选 | A53 落地 | EL 层 | MMU/GIC/timer | 对 S-EL1 的适配成本 |
|---|---|---|---|---|
| Zephyr | 多个真机板 + Jailhouse AMP | NS-EL1 | 齐 | 需自改 Secure 状态 + 专有入口协议 |
| FreeRTOS | Zynq US+ 官方 demo | **EL3 裸机**（EL1 为未测 guest） | GIC-400 寄存器级；无 MMU 管理 | 形态不匹配 |
| RT-Thread | QEMU 虚拟板为主 | NS-EL1 | MMU 维护中 | 同 Zephyr |
| OP-TEE | 多平台量产 | **S-EL1** | 齐 | 体量大 + 专有 EL3 协议适配 |

---

## ③ Socionext Milbeaut（M10V/M20V）公开资料

### 3.1 主线 Linux：只有 M10V，且是 32 位 Cortex-A7【网页一手，确定】

- LKML 2018-11-18 起，Socionext 工程师 Sugaya Taichi 提交 14 片补丁
  "[PATCH 00/14] Add basic support for Socionext Milbeaut M10V SoCs"
  （https://lkml.iu.edu/hypermail/linux/kernel/1811.2/index.html ；v4 系列存档
  https://lkml.iu.edu/hypermail/linux/kernel/1902.3/02441.html ）。
- `arch/arm/mach-milbeaut`（32 位 arm 平台目录）至今仍在主线，仅 3 个文件：Kconfig、Makefile、platsmp.c
  （https://github.com/torvalds/linux/tree/master/arch/arm/mach-milbeaut ）；
  MAINTAINERS 里 "MILBEAUT ARCHITECTURE" 由 Sugaya Taichi / Takao 等维护
  （https://www.kernel.org/doc/linux/MAINTAINERS ）。
- `milbeaut-m10v.dtsi` 原文（读自 master，https://raw.githubusercontent.com/torvalds/linux/master/arch/arm/boot/dts/socionext/milbeaut-m10v.dtsi ）：
  `compatible = "socionext,sc2000a"`，**4×Cortex-A7（32 位 ARMv7）**，`arm,cortex-a7-gic`、
  `socionext,milbeaut-m10v-ccu`（时钟）、`socionext,milbeaut-timer`（32 位重载定时器）、
  `socionext,milbeaut-usio-uart`（注释 `/* Enable this as ttyUSI0 */`）、`socionext,milbeaut-smp-sram`
  （副核经 SRAM bringup）。
- USIO/UART 驱动自内核 5.1 进入主线（CONFIG_SERIAL_MILBEAUT_USIO，
  https://www.kernelconfig.io/CONFIG_SERIAL_MILBEAUT_USIO ）；FreeBSD 也 import 了 5.1 的 Milbeaut DTS
  （https://cgit.freebsd.org/src/commit/?id=0db636cb5e9747c177d4fe9ae36c20987819a1b6 ）。
- **对本项目的两个交叉印证**：① 主线 usio-uart 就是相机控制台 `ttyUSI0` 对应的 IP（本项目复现配方即用
  `console=ttyUSI0`）；② 但 **M10V 是上一代（SC2000，A7/32 位，面向无人机/运动相机）**，与 M20V
  （4×A53/64 位，8 GiB LPDDR4X）不同代——**M20V 在主线内核中没有任何支持**。HYPOXIC 也直接写明：
  "Upstream has not been updated with this processor"（见 3.2）。

### 3.2 M20V：无主线支持，但 GoPro GP2 提供了同芯片公开先例【网页一手（独立研究者），确定】

GoPro HERO10/11 的 GP2 = Socionext Milbeaut M20V（代号 "Karine"），HYPOXIC 拆解与研究两篇（内容为
研究者实测，属一手逆向数据、二手发布渠道）：

- HERO10 拆解（https://gethypoxic.com/blogs/technical/gopro-hero10-teardown ，2021-09 前后）：
  - "GP2 is a Socionext Milbeaut M20V 'Karine'；ARM Cortex-A53 with 4 cores；ASLR is disabled.
    **EL-3 bootloader, EL-1 RTOS**"；
  - "**RTOS provided by Socionext and is T-Kernel**"（与本项目 `rtos.bin` 同源同构）；
  - "GP2 is now an ARM ARMV8 running 64bit Linux and 64bit GoPro's application RTOS code on top of
    Socionext's middleware"；
  - "Firmware updates are now signed but appears sideloading is possible"；
  - "**Upstream has not been updated with this processor and we made a GPL request**"（证实 M20V 无主线支持）；
  - Design Wins 表：M20V，Target ID 0x2751，2GB SDRAM（GoPro 用 2G，本机 8G）。
- HERO11 Mini GP2 深度研究（https://gethypoxic.com/blogs/technical/socionext-gopro-gp2-research ，2023-01 前后）：
  - "Quad aarch64 Cortex-A53 up to 800MHz, 1GHz overdrive"；"**Linux on one core, RTOS t-Kernel on the
    other three**"——与我们相机的核分工完全一致（`OH-L2\README.md`：rtos.bin 跑 3 核）；
  - RTOS 侧串口命令接口：`t dbg on` 开调试、`t frw mcu heartbeat 0` 关看门狗心跳（说明 RTOS 侧有一条
    文本命令通道，供后续交互实验参考）；
  - **固件分区表与加载地址**：Boot/EL3 代码 @0x08200000、Bootstrap2 @0x18003000、EL3 Code @0x40000000、
    **RTOS 分区 @0x40200000**、Linux @0x50080000、DTB @0x50000000、RootFS @0x45400000——
    与本机 EL3 入口 0x08200408 同处 0x0820xxxx 区段（`OH-L2\reports\439-…`）；
  - **容器格式**：`[b'MILBEAUT'] [u16:type] [u16:partition] [u32:length]` 头 + 可选签名头
    （'GPRO' magic、ECDSA NIST256p r/s、SHA256）——我们 `OH-L2\patch\PATCH.md` 里描述的"原厂容器格式"
    应与之同族（待逐字节比对，见待证项）；
  - 安全侧：bootrom 只接受签名 SD.DAT/USB 镜像（变砖无第三方恢复）；bootstrap 密钥在 eFuse，
    分区密钥硬编码在 bootstrap；
  - JTAG 已定位并有 OpenOCD 初版配置（其 GitHub 仓库）。
- **GoPro GPL 源码**：GoPro 按 GPLv2 公开了 GP2 的 Linux 内核源码，HYPOXIC 存档在
  https://github.com/hypoxic/GP2-linux-4.19.124 （标题："GoPro Open Source GP2 Linux 4.19.124"）——
  **与本项目内核同主版本（4.19）**；M20V 的 Linux 侧平台代码（SoC init/驱动/DTB）从此可公开获得。
  RTOS（T-Kernel）侧无对应公开（T-License 不强制披露，见 ①）。工具脚本另见
  https://github.com/hypoxic/GoPro-Research 。

### 3.3 bootloader / ATF / SDK：无公开移植【否定性结论 ◇】

- U-Boot：检索 denx 源站/邮件列表关键词 "milbeaut"，无任何 Milbeaut 平台支持或 patch 系列命中；
- Trusted Firmware-A：官方文档平台列表无 Milbeaut（https://trustedfirmware-a.readthedocs.io 检索无命中）；
- Socionext 官方只对客户发 SDK（SC2000 新闻稿明言 "Samples and SDKs are available today"，
  https://www.prnewswire.com/news-releases/socionext-introduces-new-milbeaut-image-processor---the-most-advanced-and-full-featured-4k-product-available-today-300385282.html ）；
  Socionext 公开 GitHub 上无 M20V BSP。
- 结论：**Milbeaut 的 bootloader/ATF 层公开度为零；启动链（EL3 固件、RTOS、Linux 平台代码）只有
  GoPro GPL 的 Linux 侧一例公开**。

---

## ④ SC2006B 或同类相机固件公开逆向研究（快速判断）

- **SC2006B / SC2006：公开网络零命中**。两次检索（含 "SC2006B" + Panasonic/Milbeaut 限定）均无结果——
  芯片型号层面无公开资料（ datasheet 亦未见）○。
- **Panasonic 侧**：存在社区逆向，先例是 **"Magic Lumix"**（Panasonic S9，EOSHD 报道：
  在 XPAN 6K 模式解锁全画幅 48fps，"a Panasonic equivalent to Magic Lantern"，
  https://www.eoshd.com/featured/mighty-panasonic-s9-gets-full-frame-48fps-in-xpan-6k-mode-with-magic-lumix-hack ）
  ——说明 Panasonic 固件可被社区改，但对象不是 S5M2X/SC2006B ◇。
- **最近邻参照**（非 Milbeaut）：FujiHack 对 Fujifilm X-A2 的固件概览
  （https://wiki.fujihack.org/rtos ）：富士在 RTOS 上做了自研兼容层，历史上从 VxWorks → NORTi →
  ThreadX 迁移，约 100 个任务、无 malloc、全部巨型全局数组——证明"消费相机固件公开逆向"路线可行，
  也提示相机厂 RTOS 层的通用套路（兼容层 + 固定内存布局）。
- **同类 SoC 参照**：GoPro 生态（GoPro Labs 的 QR/固件改造为官方容忍形式；
  HYPOXIC 的 GP2 研究与 GPL 源码存档，见 ③）——**M20V 生态的公开逆向工作全在 GoPro 侧**。
- 判断：SC2006B 专属公开逆向**不存在**；做本项目时可借力的是 HYPOXIC 的 M20V 资料与 GoPro GPL 源码，
  而不是任何 SC2006B 先例。

---

## 综合结论：最优复用路径

把"从零写 RTOS"拆开看，它包含三块工作，公开生态对每块的可复用度完全不同：

| 工作块 | 可复用度 | 依据 |
|---|---|---|
| 内核核心（调度/IPC/内存原语） | **高**（三种现成 RTOS 任选；T-Kernel 核心也开源） | ② 各家文档/源码；① GitHub |
| M20V 平台层（MMU 页表/GIC/timer/SMP/外设 init） | **低**（Linux 侧可抄 GoPro GPL 4.19.124 与主线 usio/时钟/timer 驱动；RTOS 侧无现成） | ③ |
| **S-EL1 专有层（EL3 入口协议、SMC/PSCI 应答、TrustZone 约束、容器打包）** | **零**（全世界唯一已知同类实现是原厂 rtos.bin 本身，闭源） | ②③（无任何 S-EL1 RTOS 案例）；①③（协议未公开） |

第三块是决定性瓶颈。三家 RTOS 都没有 S-EL1 形态（Zephyr/RT-Thread 是 NS-EL1，FreeRTOS 官方端口是
EL3 裸机），把它们搬进 S-EL1 所需的改造（Secure 状态约束、专有 EL3 入口协议、MILBEAUT 容器打包、
与 bootmon/loader1 的共存验证）恰好就是第三块的全部内容——**搬 RTOS 不省第三块，还平添第一块的集成面**。

结合本项目已有实测（◆，见 `OH-L2\reports\439-安全世界身份与安全半区实测.md`：取景待机时安全半区 2 GiB
只有 5 个非零字节；`OH-L2\reports\440-L2突破-Linux拿到1561MiB.md`：compress_pr 打成永远失败后 Linux 照常
拉起），S-EL1 载荷的真实职责极小：应答 EL3/PSCI 的 CPU_ON(3)、保住 3 核与内存墙、不干扰 Linux。
**所以路径排序是**：

1. **黑盒保留原厂 rtos.bin（当前路线，已验证）**——零工作量、行为已知；其 T-License 法律面也干净
   （我们不改它就不触发任何许可义务）。
2. **从零写极小 S-EL1 stub（若需摆脱黑盒）**——几百~几千行：入口协议适配（对照 GoPro GP2 分区表/入口
   地址与本地反汇编）+ SMC/PSCI 应答 + 3 核 park + 最小命令通道（GoPro 侧证明 RTOS 串口命令通道存在且
   可关看门狗）。代码可摘抄 OP-TEE 的 S-EL1 运行时片段与 FreeRTOS CA53 端口的 EL 上下文管理（均宽松许可）。
   这是"从零写"的正确范围——它不是"写一个 RTOS"。
3. **不推荐**：把 Zephyr/RT-Thread/FreeRTOS 移植到 S-EL1（改造量 ≥ stub，收益 ≈ 0）；
   自己编译 T-Kernel 移植 M20V（内核核心可复用，但平台层 + S-EL1 层全要自己写 = 路径 2 + 额外维护负担；
   唯一价值是保留 T-Kernel API 兼容性——而本项目在 S-EL1 侧并不需要跑第三方应用）。

一句话：**"真的从零"只对 stub 成立；对 RTOS 不成立也没必要——先黑盒复用，再视需要写最小 stub。**

---

## 待证项（附建议查法）

1. **GoPro GPL 源码的可用度**（影响最大）：clone https://github.com/hypoxic/GP2-linux-4.19.124，
   grep `usio/milbeaut/sc2006/t-kernel` 与本机 vendor kernel 4.19 对照——若 SoC 平台代码接近，
   Linux 侧驱动问题可直接对照修（服务 `exit 21` 那条线无关，但成像管线 L2/L3 有用）。
2. **容器格式同族性**：把 `OH-L2\patch\PATCH.md` 的容器头字节与 HYPOXIC 公布的
   `[MILBEAUT][type][partition][len]` + 'GPRO' 签名头逐字段比对（本地已有 patch 二进制，半天工作量）。
3. **rtos.bin 与 T-Kernel 规范的对应度**：对 rtos.bin 反汇编里的系统调用表/字符串
   （tkl_tsk_* / TK_* 等）与 T-Kernel 2.0 spec（https://www.tron.org/specifications ）比对，
   估计原厂基于哪一代 T-Kernel——决定"引用其行为写 stub"时的接口细节可复用度。
4. **Zephyr 能否定制到 Secure EL1**：主线无先例（本报告否定性结论），若认真考虑路径 3 需读
   Zephyr aarch64 启动代码确认 EL 状态处理是否可改（估计仍要自己写 SMCC 入口，结论大概率不变）。
5. **SC2006B 与 GP2 的 SoC 定制差异**：GoPro 是 2GB SDRAM，本机 8GB LPDDR4X 且有 TrustZone 安全半区
   （GP2 拆解未提 TZASC 细节）——M20V 或有安全子系统配置差异，影响 stub 的内存墙假设。

## 来源清单（全部访问于 2026-12-07）

| # | 来源 | 等级 |
|---|---|---|
| S1 | https://github.com/tron-forum/tkernel_2 （T-Kernel 2.02.00，T-License 2.2） | 一手 |
| S2 | https://github.com/tron-forum/tkernel_2/tree/master/kernel/sysdepend （仅 em1d/tef_em1d） | 一手 |
| S3 | https://www.tron.org/download/index.php?route=information/information&information_id=57&language=en （T-License 2.x FAQ） | 一手 |
| S4 | https://www.tron.org/download/index.php?route=product/product&path=25_28&product_id=104&language=en （T-License 2.0 全文） | 一手 |
| S5 | https://www.tron.org/blog/2023/09/post-1767 （μT-Kernel 3.0 3.00.06 + BSP 清单） | 一手 |
| S6 | https://docs.zephyrproject.org/latest/boards/arm64/index.html （ARM64 板卡清单） | 一手 |
| S7 | https://docs.zephyrproject.org/latest/boards/qemu/cortex_a53/doc/index.html （GIC/timer/PSCI） | 一手 |
| S8 | https://docs.zephyrproject.org/latest/boards/arm64/imx8mp_evk/doc/index.html （真机 A53；Jailhouse AMP） | 一手 |
| S9 | https://baylibre.com/case-studies/enabling-zephyr-rtos-on-armv9-a-arm-cortex-a320 （A320/PR96852） | 二手 |
| S10 | https://github.com/FreeRTOS/FreeRTOS-Kernel/tree/d43062ba7862f6c354ca414b411958ce12a7187f/portable/GCC/ARM_CA53_64_BIT （官方 CA53 端口） | 一手 |
| S11 | https://raw.githubusercontent.com/FreeRTOS/FreeRTOS-Kernel/d43062ba7862f6c354ca414b411958ce12a7187f/portable/GCC/ARM_CA53_64_BIT/port.c （EL3-only 断言原文） | 一手 |
| S12 | https://freertos.org/Documentation/02-Kernel/03-Supported-devices/04-Demos/Xilinx/RTOS-Xilinx-UltraScale_MPSoC_64-bit （demo 页，cookie 墙） | 一手（受限） |
| S13 | https://github.com/RT-Thread/rt-thread/tree/master/libcpu/aarch64 （cortex-a 层） | 一手 |
| S14 | https://github.com/RT-Thread/rt-thread/releases （AArch64 MMU 维护） | 一手 |
| S15 | https://www.nxp.com/docs/en/application-note/AN13232.pdf （RT-Thread 移植指南） | 一手 |
| S16 | https://nuttx.apache.org/docs/12.8.0/platforms/arm64/qemu/boards/qemu-armv8a/index.html （NuttX armv8a） | 一手 |
| S17 | https://optee.readthedocs.io/en/latest/general/about.html （S-EL1 定位） | 一手 |
| S18 | https://lkml.iu.edu/hypermail/linux/kernel/1811.2/index.html 、https://lkml.iu.edu/hypermail/linux/kernel/1902.3/02441.html （M10V 补丁系列） | 一手 |
| S19 | https://github.com/torvalds/linux/tree/master/arch/arm/mach-milbeaut （主线平台目录） | 一手 |
| S20 | https://raw.githubusercontent.com/torvalds/linux/master/arch/arm/boot/dts/socionext/milbeaut-m10v.dtsi （A7/32 位 + usio-uart=ttyUSI0） | 一手 |
| S21 | https://www.kernelconfig.io/CONFIG_SERIAL_MILBEAUT_USIO （自 5.1） | 二手（可核） |
| S22 | https://www.kernel.org/doc/linux/MAINTAINERS （MILBEAUT 维护者） | 一手 |
| S23 | https://cgit.freebsd.org/src/commit/?id=0db636cb5e9747c177d4fe9ae36c20987819a1b6 （FreeBSD import） | 一手 |
| S24 | https://gethypoxic.com/blogs/technical/gopro-hero10-teardown （GP2=M20V、EL3+EL1 RTOS、RTOS=T-Kernel、GPL 请求） | 一手（独立 RE） |
| S25 | https://gethypoxic.com/blogs/technical/socionext-gopro-gp2-research （1 核 Linux + 3 核 T-Kernel、分区表、容器格式、签名） | 一手（独立 RE） |
| S26 | https://github.com/hypoxic/GP2-linux-4.19.124 （GoPro GPL Linux 4.19.124 存档） | 一手（GPL 存档） |
| S27 | https://github.com/hypoxic/GoPro-Research （GP2 工具脚本） | 一手（独立 RE） |
| S28 | https://www.prnewswire.com/news-releases/socionext-introduces-new-milbeaut-image-processor---the-most-advanced-and-full-featured-4k-product-available-today-300385282.html （SC2000/M10V=SDK 只对客户） | 二手（官方通稿） |
| S29 | https://wiki.fujihack.org/rtos （富士相机固件 RTOS 兼容层概览） | 一手（独立 RE） |
| S30 | https://www.eoshd.com/featured/mighty-panasonic-s9-gets-full-frame-48fps-in-xpan-6k-mode-with-magic-lumix-hack （Magic Lumix） | 二手 |
| S31 | 项目本地：`OH-L2\README.md`、`OH-L2\reports\439-安全世界身份与安全半区实测.md`、`OH-L2\reports\440-L2突破-Linux拿到1561MiB.md`、`OH-L2\patch\PATCH.md`（◆ 实测/反汇编） | 项目一手 |

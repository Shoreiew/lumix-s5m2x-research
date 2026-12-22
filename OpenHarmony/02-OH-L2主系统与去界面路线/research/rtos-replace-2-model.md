# 模拟器模型能力调查：能否验证「自写 S-EL1 stub 替换 rtos.bin」

调查日期：2026-12-07。
对象：<BUILD_SERVER_IP>:~/s5m2-emulator（QEMU 9.2.4 定制，机器模型 `s5m2`，GPL-2.0-or-later）。
方法：SSH 只读检查源码与文档；源码快照已拉到本地 `.zwork/derived/s5m2-emulator-snapshot/`（含构建树版 s5m2.c、两个补丁、run.sh、README、docs、工具脚本），引用可直接在快照里复核。

## 行号基准（重要）

模型源码存在两份：

- **构建树版**（实际编译进 qemu-system-aarch64）：`~/s5m2-emulator/work/qemu-s5m2/qemu-9.2.4/hw/arm/s5m2.c`，8727 行（快照文件 `.../work/qemu-s5m2/qemu-9.2.4/hw/arm/qemu-build-tree__s5m2.c`）。下文行号一律指这份，记作 **BT**。
- **仓库版**：`~/s5m2-emulator/emulator/qemu/s5m2.c`，8698 行，比构建树版**旧**（build.sh 每次构建把仓库版拷进源码树，说明上次构建后仓库版未更新或构建树版被手工改过——`diff` 显示构建树版多 3 处：S5M2_SDHCI_BASE/SPI 环境变量、S5M2_HIDRAM 实验内存、CCU clk 挖洞，净 +29 行）。
- 换算：BT 行号 ≤2563 两版相同；2572–7913 区间仓库版 = BT − 8；≥7992 区间仓库版 = BT − 29。
- build.sh（快照 `emulator/build.sh`）证实：两个补丁 `arm-board-smc.patch`、`arm-gic-sgi1r.patch` 打进 QEMU 树的 `target/arm/cpu.h`、`target/arm/helper.c`、`hw/intc/arm_gicv3_common.c`、`arm_gicv3_redist.c`，模型文件拷入 `hw/arm/`。

---

## 结论摘要（置信：确定，全部一手代码证据）

1. **模拟器对「替换 rtos.bin」几乎不设防，但对「S-EL1」这个身份完全不建模**。`--rtos FILE` 可以直接把任意镜像喂到 rtos.bin 的装载地址（无任何校验），核 1-3 由模型预置成 **Non-Secure EL1h** 启动它——模拟器里 rtos.bin 根本不在 S-EL1 跑，也没有 TZASC/secure monitor。因此模拟器**能**验证 stub 的功能逻辑（握手、descriptor 解压、CPU_ON 请求、SMU 失败路径），**不能**验证 S-EL1 特权身份、TZASC 配置和 monitor SMC 服务在真机上的正确性。
2. PSCI 走 QEMU 内置 PSCI 0.2（SMC conduit），板级只有一个自定义 SMC 处理器（SD DMA bank 切换）；没有 EL3 monitor 镜像。Linux/OH 对 S 侧的唯一接口依赖被证明就是「PSCI 0.2 via SMC 可用」。
3. 439 报告（<workdir>\analysis\439-S5M2X稳定调试路径总表与作业方案.md:62）原文是「TCG 不建模 cache；`--full` 只跑 S02/S03/S10」；「模型不建模 TrustZone」的直接证据在源码里：BT:7914 区作者注释自证「模型不建模 TZ/解码」，且全文无 TZASC/TrustZone/secure 建模代码。

---

## ① `--full` / camera 链的「模型直载」跳过了什么

### run.sh 的模式到环境变量映射（快照 `emulator/run.sh`）

- `--full`：`-kernel artifacts/ram/kernel_13.8mb.bin`（解压好的 ARM64 Image）+ `-dtb`（单核 DTB）+ rootfs1/2 经 `-device loader,file=…,addr=0x4012a0000/0x4016a0000` 直接放进 RAM（run.sh:24-31 注释、full 分支）。若 `artifacts/ram/rtos.bin` 存在（**实测存在**，1,724,928 字节），自动 `export S5M2_RTOS`（run.sh full 分支 `[[ "$RTOS_SD_BOOT" == "0" && -z "$RTOS" && -f ... ]] && RTOS=...`）。
- `--camera-ui` → 改成 `camera` → 改成 `full`：RAM 提到 4041M，默认 `RTOS_PAYLOAD=work/dec/all/06_compress_pr.bin`，DTB 由 `artifacts/ram/s5m2-real.dtb` 现场改（fdtput **删掉 /cpus/cpu@0..2 节点**、把 /shared_commem 与 /soc/snrtos0@6/@7 status=okay——run.sh camera 分支），并 `export S5M2_BOOT_AFF3=1 S5M2_EXTRA_MEM=1 S5M2_RTOS_DELAY_MS=4000 S5M2_RTOS_MPIDR/HANDSHAKE/NOPSTART/HIRAM/L2FIX=1 S5M2_IPCU_SPI_QUIET=1 S5M2_NAND_CMD=1`。
- `--boot-from-nand`：宿主侧 `tools/prepare-nand-boot.py` 按 NAND 逻辑块映射提取 boot 分区（program 区 0x2cc0000 → kernel.bin/camera.dtb/rfs1/rfs2/rtos.bin，紧随其后 0x1000000 → 06_compress_pr.bin；快照 `emulator/tools/prepare-nand-boot.py`），全程**绕过**固件验证器。

### 「直载」跳过的是两个执行阶段，不是组件本身

- **跳过原厂 Loader1**：真链里 Loader1 从 SRAM `0x08200000` 执行——NAND 分区校验、DDR 训练、MICON 应答、把 RTOS/U-Boot 搬到目标地址、写入口槽 `0x08400200`（docs/stock-loader1-boot.md 的核对表）。模拟器在 `--full`/`--camera-ui` 下不做这些：镜像由 QEMU 进程直接放进最终物理地址。
- **跳过 U-Boot**：真链 CPU3 进 U-Boot `0x400180000`，由它解压内核、布置 rootfs 再 `Starting kernel`；模拟器用 `arm_load_kernel` + loader 设备一步到位。
- **不跳过** rtos.bin / compress_pr 组件本身：camera 链默认仍然装载 rtos.bin（artifacts 版）和 compress_pr payload，只是「搬运」环节换成模型；只有显式 `--rtos-payload`/`--rtos-lz4`/`--rtos-from-sd` 或删掉文件才会改变参与方。

### 4 个核各从哪进入（BT:8116-8420 machine init + BT:1570-1690 唤醒代码）

| QEMU CPU | affinity | 角色 | 进入方式 |
| --- | --- | --- | --- |
| 0 | `S5M2_BOOT_AFF3` 时 = **3**，否则 0（BT:8397-8400 `object_property_set_int(cpuobj, "mp-affinity", n ? n-1 : 3)`） | Linux/OH | CPU 复位即跑：`s->boot.loader_start = S5M2_KERNEL_LOAD (0x403880000)`，`psci_conduit = QEMU_PSCI_CONDUIT_SMC`，`arm_load_kernel`（BT:8586-8595）。无固件参与。 |
| 1-3 | `S5M2_RTOS_MPIDR` 时 MPIDR&3 = 0-2（BT:1584-1592，注释：真实设备 RTOS 占 cpu@0-2，Linux 用核 3） | rtos.bin（T-Kernel） | 属性 `start-powered-off` + PC 预置 `S5M2_RTOS_BOOT=0x40F926000`（BT:8413-8418）；虚拟 4000 ms 后 `s5m2_rtos_timer → s5m2_rtos_arm_core(n)`（BT:1660-1666）：核降到 **EL1h**、`scr_el3 = SCR_RW|SCR_NS`、`hcr_el2=HCR_RW`、预置 MAIR/TCR/TTBR0_EL1=0x40F300000 页表/SCTLR/CPACR、PC=**trampoline 0x40F600000**（BT:1596-1656）。trampoline 按 MPIDR 算栈 `0x40F700000+(n+1)*64KiB` 后 `br 0x40F938020`（S5M2_RTOS_ENTRY，BT:83-108）。 |
| 1-3（无 RTOS 镜像时） | 同上 | 空闲 | 保持 powered-off，「等 PSCI 拉起」（BT:8116-8118 注释）——Linux 用 QEMU 内置 PSCI CPU_ON 拉它们。 |

`s5m2_rtos_arm_core` 的关键注释（BT:1593-1601，原文摘录）：

```
/* RTOS 是 EL1 代码：它自己的初始化设的是 VBAR_EL1(0x40F926018)、
 * CPACR_EL1(0x40F988BA8)、TTBR0_EL1、SCTLR_EL1(0x40F926438)。
 * 若让核停在 EL2，VBAR_EL2 是 0，svc 一跳就进空向量表然后 udf 死循环。
 * 所以这里降到 EL1h，并预置好 EL1 的 MMU 状态。 */
cpu->env.cp15.scr_el3 = SCR_RW | SCR_NS;
```

### 这证明 Linux/OH 对 S 侧服务的依赖有多小

- 纯 `--full`（单核 DTB、mem=160M）下 **Loader1、rtos.bin、compress_pr、U-Boot 全部缺席**，Linux 一样启动到 root（439 报告 62 行：「7/7 到首屏；init=/bin/sh 得 root」——◆实测）。
- camera 链里 Linux 与 RTOS 共存但互不启动对方：Linux 的核是 `arm_load_kernel` 复位直跑的，不是 PSCI CPU_ON 拉的；RTOS 三核是模型定时器直接唤醒的。真链中「CPU2 上的 RTOS 通过 PSCI 请求启动 CPU3」（stock-loader1-boot.md 核对表）这条依赖在直载模式下被整体绕开。
- 剩下的唯一 S 侧接口是 **PSCI 0.2 via SMC**（BT:8589），由 QEMU 内置实现（见②）——接口本身不依赖提供者是谁。这正是「自写 stub 只需实现同等 PSCI/启动 ABI 即可替换 rtos.bin」假设在模拟器侧的最大支撑。
- 附带证据：camera DTB 把 /shared_commem、/soc/snrtos0@6/@7 标为 okay 但模型只给 shared_commem 挂 1 MiB 普通 RAM（S5M2_EXTRA_MEM，BT:8126-8130），Linux 起来不需要 RTOS 应答门铃也能完成启动。

## ② EL3 monitor / PSCI / SMC 处理

- **PSCI**：QEMU 9.2.4 内置 `arm_handle_psci_call()`（target/arm/helper.c），conduit 由板级设为 SMC（BT:8589）。`emulator/tests/sd-dma-window.py` 的回归描述明确含「标准 PSCI 调用正常」（emulator/README.md 回归表）。**没有自定义 monitor 固件镜像**，`--kernel` 启动路径不加载任何 EL3 代码。
- **板级 SMC 钩子**（问题②的「对应函数」）：`arm-board-smc.patch` 在 `ArchCPU` 加 `smc_handler/smc_opaque` 字段，并在 helper.c 的 PSCI 分发点最前面插入：`if (cs->exception_index == EXCP_SMC && cpu->smc_handler && cpu->smc_handler(cpu, cpu->smc_opaque)) return;`——板级钩子先吃掉 SMC，返回 false 才落回 PSCI。
- s5m2 注册的钩子是 **`s5m2_sd_dma_smc`**（BT:2484-2521，BT:8590-8592 注册到 first_cpu）：
  - 只处理 `S5M2_SMC_REG_UPDATE = 0x8200c001`（x0），x1 选控制器（0x140fc0d0=slot0 / 0x140fc0f0=slot1），x2 为 DDR bank（0 或 2 GiB），x4 必须等于 `S5M2_SD_DMA_REG_MASK 0xfffffffc0`；功能是 `memory_region_set_alias_offset` 把 SD DMA 窗口切到另一段 DDR。
  - 函数内注释：「The firmware's SD driver ... selects the UHS-I controller's DDR bank through the **secure monitor**」；emulator/README.md 布局表同样写「数据窗口可由原厂驱动通过 SMC 在两段 2 GiB DDR 间切换」。
  - 语义解读（◇高置信推断）：真机确有一个 secure monitor 在服务这个 SMC；模型不实现 monitor，而是直接在 TCG 异常分发点替它干活。除这一个调用外，模型**没有**任何 monitor/EL3 服务；非 PSCI 的其他 SMC 调用在模型里没有处理者（会走无 EL3 代码的异常路由，实际等价于不支持）。
- **跨 secure 组 SGI**：`arm-gic-sgi1r.patch` 给 GICv3 加属性 `ns-sgi1r-group1s`，允许 Non-secure ICC_SGI1R 命中 Secure Group 1 SGI（对应真机固件在 GICR_NSACR 授权 SGI 15，stock-loader1-boot.md 有 ◆ 记录）。s5m2 在唤醒 RTOS 核时预置 `gicr_igroupr0 |= BIT(0)|BIT(15)`（BT:1646-1651）。这是对 GIC 安全扩展行为的**局部**模拟，不是 TZASC。

## ③ `--camera-ui` 链里 rtos.bin 与 compress_pr payload 怎么喂进去

### rtos.bin

- 参数：`run.sh --rtos FILE`（env `S5M2_RTOS`）；camera 链默认取 `artifacts/ram/rtos.bin`；`--boot-from-nand` 时取 NAND 提取件。SD verifier 链 `--rtos-from-sd`（要求不带宿主 RTOS 镜像）。
- 模型侧：`s5m2_load_into(machine->ram, S5M2_RTOS_BASE - S5M2_RAM_BASE, "S5M2_RTOS")`（BT:8153-8157）——**直接按固定物理地址 0x40F926000 载入，无长度/哈希/签名校验**。`S5M2_RTOS_SEGS` + `S5M2_SEG2..6` 可选加载程序存储表段 2..6（BT:8077-8096）。`S5M2_RTOS_HIRAM` 再把镜像拷一份到 0x1_0F926000（MMU 关闭阶段 VA=PA 的别名区，BT:8283-8288）。
- 启动前后由模型打补丁（`s5m2_rtos_boot_fixups`，BT:7587-7613）：`S5M2_RTOS_NOPSTART` 把 0x40F926010 改 nop；`S5M2_RTOS_L2FIX` 把 L2 描述符 UXN 位清掉（BT:7588-7612）——这些是让原厂 rtos.bin 能在模型环境跑起来的适配，stub 作者在真机上要自己等价完成。
- **`--rtos FILE` 完全没有信任逻辑**：任意文件都接受。这就是替换 stub 的现成入口。

### compress_pr payload

- 参数：`--rtos-payload FILE`（env `S5M2_RTOS_PAYLOAD`，容器件）或 `--rtos-lz4 FILE`（env `S5M2_RTOS_LZ4`，raw LZ4 块，互斥，run.sh:33-38）。camera 链默认 `work/dec/all/06_compress_pr.bin`。
- 模型侧装载函数 **`s5m2_stage_rtos_payload`**（BT:7008-7120）：
  - payload ROM 映射到 `S5M2_PAYLOAD_SOURCE=0x42D0E0000`，解包目标 `S5M2_PAYLOAD_DEST=0x41CA36000`（常量 BT:455-460）；
  - 在 lowram 的 `S5M2_PAYLOAD_DESCRIPTOR=0x80100` 写 3 字描述符 {unpacked, packed, 0}，注释「The RTOS must decompress the payload」——解压仍由 rtos.bin 执行；
  - **信任逻辑**（BT:7034-7064）：
    1. raw 块（`--rtos-lz4`）：长度 1B–16 MiB 即接受，`S5M2_RTOS_UNPACKED` env 可覆盖解压后大小（V3.7 常量对其它 body 无效的注释在 BT:7041-7046）；**跳过哈希校验**，只打印 SHA-256；
    2. 容器件（`--rtos-payload`）：读 8 字节头 {unpacked, packed}。等于 V3.7 常量 {0x225C580, 0xE176AD} → 按 V3.7 处理；等于 V3.6 头 {0x22694f0, 0xe12385} → 换 descriptor 偏移/lcd_plane/hash；两个值都落在 0x100000..0x4000000/16MiB 内 → `header_trusted=true`，按外来容器头处理（注释点名 S5M2X V2.7）；
    3. 其余情况用 V3.7 常量，随后对 LZ4 块做 **SHA-256 白名单**（`s5m2_v37_app_sha256`；V3.6 hash fbd818a9...），不匹配直接 `error_report` + `exit(1)`（BT:7105-7110）。
- `--rtos-from-sd`/`--rtos-bundle`（客机真实路径）：`s5m2_sd_boot_poll`（BT:7697-7750）轮询 lodram1 的 mailbox `0x08400200` == 0x40F926000（客机固件写好的信号），bundle 模式先 `s5m2_open_sd_bundle`（魔数 `S5RTOS01` + base/app/NAND 三段 SHA-256 + zlib 解压，BT:7655-7694）；然后模型再做一次 base/app SHA-256 白名单（base af6889c4...、app s5m2_v37_app_sha256），通过后 `async_run_on_cpu(cpu0, s5m2_sd_start_linux)`——把 CPU0 重置为常规 Linux 启动 ABI（`arm_emulate_firmware_reset(cpu, 2)`，BT:7615-7632）。**这层白名单是 QEMU 进程（宿主）做的，不是客机固件**；`--rtos-from-sd` 时替换件会在这一步被拒。

## ④ TrustZone / TZASC 建模程度

- 全文件检索（两版 s5m2.c）：`tzasc`、`trustzone`、`trust_zone` **零命中**；`secure` 只出现在注释（GIC PPI 分组注释 BT:471、SMC 钩子注释 BT:2497）与 `scr_el3=SCR_RW|SCR_NS` 这类启动状态设置（BT:1599），**没有任何 secure 地址空间、NS 位控制、TZASC 控制器的寄存器模型**。
- 作者自证（BT:7914-7921，S5M2_HIDRAM 实验注释原文）：

  ```
  /* 实验：把 0x5_00000000 起的 4 GiB 也 backing 起来。……模型不建模 TZ/解码，
   * 所以这里只回答"软件有没有去碰"，不回答"硬件有没有解码"。 */
  ```

- Loader1 全链复现模式（`S5M2_LOADER1_BOARD` + `--loader1-control/ddr`，stock-loader1-boot.md）注释提到 Loader1「在 EL3 执行」轮询某块（BT:2082、2432），模型只是给 Loader1 的 MMIO 块建模，**没有让任何核真正跑在 EL3/Secure 状态的机制**。
- 439 报告（<workdir>\analysis\439-S5M2X稳定调试路径总表与作业方案.md:62、104）的可查原文是「TCG 不建模 cache」「--full 只跑 S02/S03/S10，不启动 psm/dfs/usbd/link/lvdp」；「模型不建模 TrustZone」在 439 文本中没有字样，但与源码事实一致（引用时建议按上面源码注释引）。

## 对实验的判定：模拟器能验证什么、不能验证什么

**能（模拟器侧闭环）**：

1. `./emulator/run.sh --full --rtos stub.bin`（或 camera 链）——stub 被放到 0x40F926000，核 1-3 以 EL1h + 模型预置页表/栈从 trampoline 进入。可验证 stub 的功能语义：VBAR/SP 设置、BSS 清理、握手寄存器、compress_pr descriptor 读取与 LZ4 解压（payload 由 `--rtos-lz4`/`--rtos-payload` 提供并可替换）、SMU_AllocMemory 永败路径、对 PSCI CPU_ON(3) 的请求（stock-boot.py 全链模式才有真实 CPU_ON 路径）。
2. `--rtos-lz4` 官方工作流（docs/firmware-testing.md「在客户机物理内存验证 RTOS 补丁」）：unpack → patch → pack → 载入 → QMP 读回内存断言。配合 `verify-rtos-patch.py`。
3. Linux/OH 侧回归：`--kernel/--dtb/--args` 直载任意内核 + rootfs（OH 服务调试不需要动固件）。

**不能**：

1. **S-EL1 身份**：模型把 RTOS 放在 Non-Secure EL1（BT:1599 固定 SCR_RW|SCR_NS），stub 在模拟器里永远不会以 Secure 状态执行，TZASC/secure 外设访问路径无法在模拟器复现。
2. **monitor SMC 服务**：除 SD DMA bank 切换（0x8200c001）外没有 monitor；stub 若依赖其它 SMC 服务，模拟器上无法验证。
3. TCG 不建模 cache、真机时序与 MICON/SRAM 快照等外围行为（439 报告已列为限制）。

综合：模拟器适合做「替换 rtos.bin」的**功能预验证**（stub 能不能把三核带起来、能不能按 descriptor 解压 payload、能不能保持 PSCI 交接），最终 S-EL1/secure 侧正确性仍必须在真机验证。

## 待证项

- trampoline 直接 `br S5M2_RTOS_ENTRY(0x40F938020)` 与真实入口 0x40F926000「设 VBAR/SP、清 BSS、发握手」的关系：BT:8413 注释说「默认走真实入口」（指 reset PC），唤醒路径却跳 ENTRY；真实入口做的哪些步骤被模型预置替代、哪些被跳过，需对照 development-notes 的轮次记录确认（快照 docs/development-notes.md）。
- 构建树版 s5m2.c 比仓库版新（净 +29 行）的原因与时间线：`git -C ~/s5m2-emulator log --oneline -- emulator/qemu/s5m2.c` 可查；本轮为只读调查未动仓库。
- `s5m2_v37_app_sha256` 常量定义与 `s5m2_sd_dma_smc` 的 bank 语义（0x140fc0d0/0x140fc0f0 控制器地址）在反汇编侧的出处，可对照 <workdir>\analysis\ 的 SD 驱动分析报告。
- `arm_emulate_firmware_reset(cpu, 2)`（BT:7620）的 EL2 语义（参数 2 = EL2？）若要在 SD verifier 链上复现 CPU_ON 行为需查 QEMU 源码 target/arm/cpu.c。

## 建议的下一步

1. 写 stub 后先在模拟器跑：`--rtos stub.bin --rtos-lz4 <patched.lz4>`，用 `observe-camera.py --cpu 1` 观察三核状态。
2. 若要更接近真链，走 `stock-boot.py` 全链模式（PSCI CPU_ON 真实发生），把 rtos.bin 换成 stub 验证 Loader1→stub→PSCI→U-Boot 交接。
3. 把「模型预置的 EL1 状态清单」（页表 0x40F300000 内容、栈、GIC PMR/igroupr0）抄成 stub 在真机 S-EL1 需要自建的最小清单——模拟器已经帮你列出了 rtos.bin 依赖的宿主环境。

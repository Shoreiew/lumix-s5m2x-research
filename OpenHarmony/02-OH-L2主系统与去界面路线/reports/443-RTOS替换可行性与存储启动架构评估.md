# 443 — RTOS 替换可行性、RTOS 真实资源需求与存储启动架构

> 对象：DC-S5M2X（MC8223X / SC2006B / Milbeaut M20V，8 GiB LPDDR4X，4×Cortex-A53），固件 V2.7
> 日期：2026-12-07
> 起因：三个问题——①能否从零写 RTOS 替代 rtos.bin；②原机 RTOS 是否真需要三核与那么多 RAM；③256 MB flash 够不够、要不要 SD 启动。
> 证据底座：`research/rtos-replace-1..4`（本轮四路调查：引导链/模拟器模型/CPU_ON 逆向/生态），及 `analysis\` 系列（128/132/251/253/254/255/260/282/290/295/335/338/437、443-data）与 OH-L2 439/440。
> 口径：◆ = 实测/反汇编/字节证实；◇ = 高置信推断；○ = 未闭环
> 合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。

---

## ⓪ 一句话结论

**"从零写 RTOS"是伪命题——L2 需要的不是 RTOS，是一个几百行的 S-EL1 stub；且机制上 rtos.bin 槽位无任何校验、可直接替换，但它在真机上是一扇"单向门"（写坏软件不可救）。**RTOS 内核本体只要 ~75 MiB、三核在 CPU_ON(3) 后基本闲置——1.6 GiB 的大头全是成像管线（app 池 + 安全半区媒体缓冲）的需求。256 MB flash 够引导链（≈35–40 MB）但装不下 OH（system.img 2 GiB）⇒ **rootfs 必须走 SD；kernel/DTB 推荐走"flash 一字节不写"的 EL3 投桩路线，L3 走"自写 app 当 SD bootloader"**。

---

## ① 重新定标：S 侧对 Linux/OH 的唯一职责

◆ 模拟器 `--full` 直载时：loader1/U-Boot 都不执行，三核 powered-off 等 PSCI 拉起，Linux 照样跑通 OH。
⇒ **Linux/OH 对 S 侧的全部依赖 = "PSCI 0.2 via SMC 可用"这个接口，与提供者无关。**

### 1.1 CPU_ON 契约已反清（◆ compress_pr 全镜像扫描）

- 全 app 只有 3 条 `smc #0`、0 条 hvc：`CPU_OFF(0x84000002)`、`SYSTEM_OFF(0x84000008)`、**`CPU_ON(0x84000003)`@VA 0x11D3D6EF4**（SMC32 约定，无 0xC3000003）；
- 包装函数 0x11D3D6EA0：**目标核硬编码 w7=3**；x2=入口、**x4=context（非 PSCI 标准的 x3）**；
- 入口/上下文从 NAND program 表 T1 读出：**U-Boot = `0x4_00180000`（T1+0x40）、DTB = `0x4_012900000`（T1+0x80）**；
- 第二调用点 0x11D208A80 = suspend 握手（入口 `0x4_00080C00`，先写魔数 0xDEADCAFEBEEF0001 @0x4_00080C08）；
- 门控：`0x0D154044` bit3 置位则不发 SMC；SMC 返回值被丢弃（恒 0）。

### 1.2 引导链事实（◆ analysis 282/09d/295）

- loader1 main(0x082020A8) 读 T1 表（32 B/项）→ 按表把 8 个子镜像全部 DMA 进 DRAM（rtos→0x4_0F926000、uboot→0x4_00180000、kernel→0x4_00200000、dtb→0x4_01290000、rootfs0/1→0x4_012A0000/0x4_016A0000）→ 只启动 RTOS；
- **U-Boot 由 loader1 预载进 DRAM 但不执行；由 compress_pr 发 CPU_ON(3) 拉起**（◆ 295 §⑤）；
- rtos.bin 是**裸 ARM64 镜像**（非 LZ4、无头无校验），load=entry=`0x4_0F926000`，1,726,976 B；入口 stub 自己 `mpidr&3` 分核、清 54.92 MiB BSS、自建页表（0x4_0FBD0000）、开 MMU 后跳 T-Kernel——**MMU/cache 是 RTOS 自己开的**，stub 也要自己做（或恒等映射裸跑）；
- **启动链全链无 hash/CRC/签名**（读成功即跳；唯一未知是 Boot ROM 是否验 loader1——换 rtos.bin 不动 loader1，不受影响）；
- S-EL1 交接环境（SCR_EL3=0x400 / SPSR / HCR_EL2 / VBAR / CNTFRQ=24MHz）由 loader1 全部配好，三核以 S-EL1 进入（◆ 253）。

---

## ② 变砖风险：rtos.bin 是单向门（◆ 335/338）

| 项 | 事实 |
|---|---|
| 救砖引擎位置 | 0x988710 / 0x7D12C0 / 0x73F0AC **三个地址全在 compress_pr 内**（58 组件排除性扫描 0 命中） |
| 能救 | program #2–#7（uboot/kernel/dtb/rootfs0/rootfs1/image7）、postboot、eep |
| **不能救** | **loader1、program#0(rtos.bin)、compress_pr、program 头**——335 原文："这三级任何一级坏了，通道就不存在" |
| 擦除块共享 | rtos 尾与 U-Boot 头共处 NAND 逻辑块 17（128 KiB）——写相邻组件断电也带坏 rtos（338 §③.5） |
| 兜底 | NAND 编程器整片回写，前提是**改前**完成含 OOB/FTL 的完整 raw dump——**目前没有**，H1-OH §六红线"不碰真机 NAND"仍有效 |

⇒ **任何动 flash 引导链的操作（含改 DTB/program）都带 🔴/🟠 风险；DRAM 投桩与 SD 路线为 🟢。**

---

## ③ 模拟器能验证什么（◆ 模型源码）

- `--rtos 文件`：直放 `0x4_0F926000`，**无任何校验**——stub 替换的现成入口；
- `--rtos-payload`（容器）按 8 字节头识别，LZ4 块 SHA-256 对原厂白名单；raw 块跳过校验（实验专用）；
- 模型 PSCI = QEMU 内置 `arm_handle_psci_call`（0.2 via SMC），无 EL3 monitor 镜像；板级自定义 SMC 仅 `0x8200c001`（SD DMA bank 切换）；
- **模型不建模 TrustZone**（作者注释自证）：模型里 RTOS 永远跑 NS EL1 ⇒ **stub 的功能语义（三核带起/描述符/PSCI 交接）可在模拟器闭环；S-EL1 身份、TZASC 行为只能真机验证**。

---

## ④ 生态结论：不用从零写，也没有现成 RTOS 可抄（◆ web 检索，31 源）

| 候选 | 结论 |
|---|---|
| T-Kernel 2.0 | 源码公开（T-License 2.2；2.0 允许闭源改版——原厂闭源的法律基础），但**无 AArch64 移植**：自己编译 = 平台层 100% 自写 |
| Zephyr / FreeRTOS / RT-Thread | A53 落地全是 **NS-EL1**；FreeRTOS CA53 端口默认 EL3 裸机；无 S-EL1 案例 |
| OP-TEE | 唯一开源 S-EL1 运行物，但 TEE 语义 + BL32 协议与专有 loader1 对不上 |
| 外部参照 | **GoPro HERO10/11 的 GP2 就是同款 Milbeaut M20V "Karine"**：HYPOXIC 公开研究证实与本机同构（EL3 + T-Kernel 三核 + Linux 一核），公开分区表/加载地址/容器头；GoPro 已 GPL 公开 Linux 4.19.124（与本机同版本）⇒ M20V 的 Linux 侧平台代码可对照 |

---

## ⑤ RTOS 真实资源需求：三核与"大 RAM"都不是刚需

### 5.1 核（◆ EL3 投核代码 + bootargs）

- core0–2 → S-EL1 T-Kernel，core3 → NS Linux；**原厂 Linux 自己就是 `nr_cpu=1`**，我们的 OH 同样单核；
- CPU_ON(3) 之后 RTOS 三核基本闲置（L2 下唯一价值 = 让 compress_pr 链活着保救砖通道）；
- 给 Linux 分核要改 EL3 的 `mpidr&3` 投核判据（0x08200124）——loader1 区不可救 → **不做**。

### 5.2 RAM 账本（◆ 437/255/439 + 本项目实测）

| 占用者 | 大小 | 归属 |
|---|---:|---|
| RTOS 内核本体（镜像 1.65 + BSS 54.92 + TCB/栈 ~19） | **≈75.5 MiB** | 真"RTOS 需求" |
| compress_pr 解压后 | 36 MB | 应用本体 |
| SMU 池 | **1274.61 MiB** | 成像缓冲（app 分配） |
| 安全半区登记缓冲（RAW_RCM 200 + video 180 + IPC/audio 2.25） | 382 MiB | 成像缓冲 |
| **本项目实证** | noalloc 后 RTOS+app 照常运行，Linux 拿 1561 MiB | 大 RAM 是成像功能的需求，不是 RTOS 的 |

⇒ 将来换 stub 还可再回收约 90 MiB（BSS 54.9 + 栈 ~19 + 池头 15；洞 E `0x4_19133810–0x4_1CA36000` 已实测 0 页被写，可划入 Linux DTB——需按 437 洞账本复核）。

---

## ⑥ 存储账：flash 够引导链，装不下 OH（◆ 实测大小）

| 内容 | 大小 | 256 MB flash |
|---|---:|---|
| 引导链：loader1 0.125 + rtos 1.65 + compress_pr 16 + U-Boot + kernel 14.5（自编 e1p Image）+ DTB 0.03 | **≈35–40 MB** | ✅ 原厂布局甚至不用动 |
| 原厂 rootfs（squashfs0 3.5 + squashfs1 19.2） | 22.7 MB | （原厂够用的原因） |
| OH **system.img** | **2048 MiB** | ❌ 8 倍于整片 flash |
| OH **vendor.img** | 512 MiB | ❌ |
| OH /data | ≥数 GB | ❌ |

⇒ **flash 只保留引导链；OH 用户态必须外置。**

---

## ⑦ 启动架构：rootfs 必须 SD；kernel 走"不碰 flash"的路

### 7.1 rootfs（必须 SD）

模拟器已验证该语义：`sd3.img`（8 GiB）三分区 = system 2 GiB→/usr、vendor 512 MiB→/vendor、data→/data，经 `ohos.required_mount` 挂载（mmcblk0p1/p2/p3）。内核侧 SDHCI 驱动现成（原厂 4.19.124 本来就读 SD 卡照片）。未证（○）：原厂 U-Boot 是否带 mmc 驱动。真机建议 ≥16 GB 卡。

### 7.2 kernel/DTB 的三条路

| 路线 | 做法 | 风险 | 时机 |
|---|---|---|---|
| A. **flash 不动 + EL3 投桩改 DRAM 里的 DTB/cmdline**（🟢 推荐） | loader1 反正把 DTB 预载到 0x4_01290000；用已真机验证过的投桩通道（385/430）改内存节点与 cmdline，1561 MiB 也这样带上真机 | 拔电即恢复 | **L2 真机落地首选** |
| B. 写 program 改 DTB（🟠） | 要触碰 block 17 共享擦除块 | 连带变砖 | 不推荐 |
| C. **自写最小 app 当 SD bootloader**（🟢，L3 形态） | compress_pr 内置 SD/FAT 栈证明 S 侧能读卡；stub/app 从 SD 读 kernel+DTB→CPU_ON(3)；**flash 完全不动，系统更新=换卡** | 模拟器先行可闭环 | L3 与 stub 一起做 |

---

## ⑧ 总路线表

| 阶段 | S 侧方案 | 存储/启动 | 备注 |
|---|---|---|---|
| **L2 现阶段（攻 launcher）** | ①黑盒保留 rtos.bin + noalloc 补丁（现状，已验证 1561 MiB） | rootfs SD；真机 kernel 走路线 A | **当前唯一阻塞（sa_main exit 0）在 NS 侧，换 S 侧不解决它** |
| L2 收口后（可选） | ②换 app（program #6，容器格式已知、可恢复） | 拿回池头 15 MiB、去掉 sdd/ICC 残留；**救砖引擎在 compress_pr 里，必须打包进自写 app 或先 raw dump** | 模拟器 `--rtos-payload` 先行 |
| L3（成像重建） | ③自写 S-EL1 stub（几百~几千行：mpidr 分核 + 页表 + PSCI 应答 + 3 核停车 + SD bootloader） | 路线 C | 落地顺序：模拟器 `--rtos` → DRAM 易失投桩 → **raw dump + 编程器演练前置** → 才谈 NAND |

**待证项**：Boot ROM 是否验 loader1（○，与换 rtos 无关）；S-EL1 交接 ELR 槽位（0x08400200 vs [0x08400040]，一次反汇编可定）；CPU_ON context 走 x3 还是 x4（真机一次即知）；U-Boot mmc 驱动（○）；T1 #0 的 alt 字段消费方式（○）；`0x5_8+` 安全 DRAM 定性（○，与 251/439 冲突）。

---

## 附：引用

- 本目录：`research/rtos-replace-1-bootchain.md`（引导链/救砖/T1 逐字段）、`research/rtos-replace-2-model.md`（模型源码）、`research/rtos-replace-3-cpuon.md`（SMC 契约）、`research/rtos-replace-4-ecosystem.md`（31 个外部来源）
- `analysis\`：128/132（program 结构与 rootfs）、251/253/254/255/260（DDR/EL3/TZASC/SMU/VA-PA）、282/290/295（恢复与启动链）、335/338（救砖边界与擦除块）、419/437（内存账本）、443-data（09d-boot 等）
- 本目录：439/440/441/442；`patch/PATCH.md`；`HANDOVER\H1-OH.md` §六（NAND 红线）
- 服务器实测：`~/oh-emu/ohos-r8/ohos-arm64-desktop/images/`（system 2 GiB / vendor 512 MiB / Image 38 MB）与 `~/oh-emu/sd/`（sd3.img 8 GiB）

*443 完。合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。*

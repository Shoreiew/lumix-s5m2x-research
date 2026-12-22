# rtos-replace-1 · 引导链与恢复通道：换 rtos.bin 的事实底座

> 日期：2026-12-07
> 问题：评估把原厂 rtos.bin（program #0，T-Kernel，S-EL1 三核）换成自写 S-EL1 stub 的可行性与变砖风险。
> 对象：Panasonic DC-S5M2X（MC8223X / SC2006B / Milbeaut M20V），固件 V2.7（内部 0x0274）。
> 口径：◆ = 实测/反汇编/字节证实；◇ = 高置信推断（多源自洽，未上真机）；○ = 未闭环。
> 证据全部来自只读检索：`<workdir>\analysis\`（335/251/253/254/255/260/282/290/295/338/419/437、443-data/09d-boot、topics/boot-firmware）、`<workdir>\OH-L2\reports\`（439/440/441）、`<workdir>\OH-L2\patch\PATCH.md`、`<workdir>\HANDOVER\H1-OH.md`。
> 注意：OH-L2\reports 下的 439/440/441 与 analysis 下同号报告无关，本文引用一律带全路径。

---

## ⓪ 结论摘要

1. **换 rtos.bin 在启动机制上没有校验障碍**（◆）：rtos.bin 是 program 容器的子镜像 #0，loader1 按 T1 表 DMA 到 `0x4_0F926000`，**无 hash/CRC/签名**，读成功即跳；加载地址 = 入口地址，S-EL1 交接环境（SCR_EL3/SPSR/ELR/CNTFRQ/HCR_EL2）由 loader1 全部配好。
2. **变砖风险的真正来源不是校验，是恢复通道**（◆/335）：SD 盲刷救砖引擎住在 compress_pr 里，**rtos.bin 写坏 = 通道不存在 = 只剩编程器**；且 rtos 尾与 U-Boot 头共用 NAND 擦除块，写相邻组件断电也会带坏它。
3. **U-Boot 由 loader1 预载进 DRAM、由 compress_pr 发 `CPU_ON(3)` 拉起**（◆/295 §⑤）；入口地址来自 **app 自己从 NAND 读回的 program 表**（entry2.load = `0x400180000`，context = entry4.load = DTB `0x401290000`）。
4. **loader1→rtos 交接时 EL3 已配好、TZASC 没找到但墙已生效**（◆/253/254）：NS 只见 `0x4_0–0x4_7` 2 GiB，墙在 loader1 阶段就已存在（训练记录由 loader1 写进 `0x4_80000000` 安全区）；TZASC/TZC 寄存器在全部可得镜像里 0 命中——配置点在 Boot ROM/NoC/strap 层，不在任何可改镜像里。
5. **stub 替换的功能断层**（◇ 推断）：不复刻 compress_pr 引导 → 盲刷通道死亡 + 成像全灭；不复刻 T-Kernel SVC 面 → 36 MB 应用无法运行（424/434：控制面 = 342 直接函数 + 52 SVC + 1 页共享数据，可兼容但非零工作量）。

---

## ① loader1 如何加载 rtos.bin

### 1.1 rtos.bin 的身份：program 组件的子镜像 #0

- program 组件 = UPD 包 58 条记录中的第 5 条 `05_program.bin`：NAND 逻辑偏移 `0x80000`，46,923,776 B，AES 加密存储（◆ `<workdir>\analysis\443-data\09d-boot\section_r3.md` §2.3）。
- rtos.bin = program 内**子镜像 #0**（T1 表第 0 项），program 内偏移 `0x200`，1,726,976 B（= 0xD2D 个 512 B 扇区 = 3373），`load = entry = 0x4_0F926000`（◆ 09d §2.5 T1 逐字段表；`<workdir>\analysis\128-program结构与rootfs分析.md`）。
- T1 表项 32 B：`load_addr(+0x00) / entry(+0x08) / start_sector(+0x10) / sector_count(+0x14) / alt_start(+0x18) / alt_count(+0x1C)`。**#0 是唯一 entry 非 0 的项**；#0 的 alt = `0x5FF/0x72F`（描述自身范围的第二段），loader1 如何消费 alt 未反汇编确认（◇ 09d 未决 1）。
- 表里**没有 magic/版本/条目数/checksum/签名/压缩标志/名字**（◆ 09d §2.4、`<workdir>\analysis\443-data\01-container-boot\section.md` §2.4：引 R128 §2.4 / R136 §2.6）。

### 1.2 loader1 的装载序列（逐指令，◆）

`<workdir>\analysis\282-compress_pr变砖的恢复方案.md` §2.1 + 09d §3.3 + `<workdir>\analysis\236-a-上电时序.md` §4.5：

```
Boot ROM → loader1 @PA 0x08200000（EL3，SCTLR_EL3.M=0 无 MMU，128 KiB：NAND 0x0，头 2 KiB + 载荷 129,024 B）
loader1 main 0x082020A8
  → 0x0820215C bl 0x08205E08(设备0, 4扇区, buf)   ; 读 T1（program 逻辑 0x80000 开头 2 KiB）
  → 按表 8 项 load/entry/start/count DMA 到各自 PA   ; rtos→0x4_0F926000, uboot→0x4_00180000, kernel→0x4_00200000,
                                                     ; dtb→0x4_01290000, rootfs0/1→0x4_012A0000/0x4_016A0000
  → 0x08202220 起：读 compress_pr 头（sector 0x16600，2 KiB）→ 把头[0]/头[4] 写进描述符 0x4_00080100
  → 读 compress_pr LZ4 载荷 → 0x4_2D0E0000（读失败/越界 → 0x08202288 b . 原地死循环）
  → 0x0820228C ldr x0,[sp,#0x68]（= entry0.entry = RTOS 入口）→ bl 0x08201DF4
  → 0x08201DF4 把 RTOS 入口写进 SRAM 0x08400200 → 走 0x08200408 eret（core0–2 进 S-EL1）
```

- 读包装 `0x08205E08` 只做三重边界检查（`offset<size`、`count<=size`、`offset+count<=size`，越界返回错误码 3），**无签名、无 CRC**（◆ 09d §3.3「读函数无签名/无 CRC；loader1 只信 flash 内容」）。
- `<workdir>\analysis\295-非破坏性SD运行系统的可行性.md` §1.2 表第 4 条：读失败 → `b .`，**无重试、无备用镜像**。

### 1.3 容器/压缩格式：rtos.bin 是裸镜像，不是 compress_pr 那款 LZ4 容器

| 项 | rtos.bin（program #0） | compress_pr（UPD 记录 6） |
|---|---|---|
| 格式 | **裸 ARM64 镜像**（◆ 128「裸 ARM64；字符串 SMP T-Kernel Version 1.00.01」；443-data/CANON「raw ARM64」） | **Panasonic LZ4 容器**（◆ PATCH.md/440 §2.4/282 §2.3） |
| 头 | 无（loader1 只信 T1 表的 load/entry/扇区数） | 2 KiB：`[0]=u32 解压长 36,160,000`、`[4]=u32 压缩长 14,783,531`、`0x008–0x7FF` 全零、`0x800` 起单个裸 LZ4 块（无 frame 头）、尾部 0xFF 填充到 16 MiB |
| 谁解压 | 无人解压——DMA 原样落 DRAM 即执行 | RTOS 原生 loader `0x10F958060` 调 `LZ4_decompress_safe`，解到 `0x4_1CA36000`（◆ 282 §2.4） |
| 校验 | 无 | 仅两道门：packed ∈ (0, 0x7DFFFFFF]、解压成功且输出长 == 头[0]；任一失败 `b .`（◆ 282 §2.4 指令） |

**对 stub 的直接含义**：自写镜像只要放对位置、长度对齐 T1 的扇区数即可被执行，**不需要复刻任何容器/压缩/签名格式**（◇ 由 1.2+1.5 的机制直接导出）。

### 1.4 加载地址与入口

- PA `0x4_0F926000`（36 位物理）；运行 VA 基址 `0x1_0F926000`，`PA = VA + 0x3_0000_0000`（◆ 443-data/CANON 规则 2，多处交叉验证：126/132/140/245）。
- entry == load == `0x4_0F926000`；首指令 `D5 38 00 A0` = `mrs x0, mpidr_el1`（◆ 239/244 真机 0x48 读回）。
- 镜像内部结构：`0x00–0x44C` 启动 stub → 大片零 → `0x10000` 起 T-Kernel 主体（◆ `<workdir>\analysis\132-全固件解包索引.md`）；启动 stub 自己分核（mpidr&3）、清 54.92 MiB BSS、写 `0x0840FFF0=0xBEEFCAFE` 三核栅栏、自建页表（页表基址 `0x4_0FBD0000`）、开 MMU/cache 后跳 `0x1_0F938020`（◆ `<workdir>\analysis\420-icache跨核一致性.md`、236-a §5）。
- **MMU/cache 是 RTOS 自己开的，不是 loader1/PSCI 开的**（◆ 420）——stub 也要自己走这一套（或保持恒等映射裸跑）。

### 1.5 有无 hash/签名校验：启动侧全链无校验，升级侧才有

| 层 | 校验 | 证据等级 |
|---|---|---|
| Boot ROM → loader1 | **未知（○）**。loader1 头只有 load/entry/size/offset 四字段，**无签名槽/哈希槽**（◆ 09d §3.1、236-a §4.1）；GP2 同芯大概率验（◇ 236-a §3.3 可能性 A），但本机未证 | ○ |
| loader1 → T1 表 | 无（表本身无校验字段） | ◆ |
| loader1 → 8 子镜像 / compress_pr | **只检查「读没读成功」，不看 magic/版本/hash/CRC/签名**；内容坏但读成功 → 照常启动 | ◆ 282 §2.4（compress_pr 路径指令级）；program 八子镜像同读函数同表结构 ⇒ 同判 ◇（335 §⑤ 表注「program 同族 [推断]」） |
| RTOS → compress_pr 载荷 | 只查 LZ4 合法 + 输出长 == 头[0]；失败 `b .` 自旋 | ◆ 282 §2.4 |
| 升级侧（.upd 引擎 0x7D12C0） | CRC32（头 0x40）+ ECDSA P-256（头 0x220）+ 每记录 SHA-256（解密后明文）+ AES-128-CBC | ◆ 09d §2.1/2.2、335 §3.5 |

> 一句话：**换 rtos.bin 不需要伪造任何签名——启动链根本没有校验点**。唯一未闭环的是「改 loader1 会不会被 Boot ROM 拒」，而换 rtos.bin 不动 loader1，不受此影响。

---

## ② SD 救砖引擎：能救什么、rtos.bin 写坏是否可救

### 2.1 三个地址的角色（◆ 335）

| 地址 | 角色 |
|---|---|
| `0x988710`（VA `0x11D3BE710`） | 盲刷查找函数：500 轮 tick 有界等待 → 探卡槽 a:/b: → 拼出 `a:\MC8223X.upd` / `a:\MC8223Xe.upd`（e 变体优先，mode=3 工程包） |
| `0x7D12C0`（VA `0x11D2072C0`） | 更新引擎 `lgn_updupdate_nand`（176 条指令，与 S5M2 的 0x7BB060 同构）；全镜像只有两个调用者：菜单升级 `0x68DD60` + 盲刷 `0x988800` |
| `0x73F0AC` | 唯一调用点：compress_pr 启动任务 `0x73E110` 内，UI 起来之前同步执行；触发条件 = 拨盘 ADC 解码==3（≈0xCC2 档）+ `prop(0x89)==1` + 双键不同时按 + ADC(ch 0x11)≤0x4D9 + `prop(0x43)==0`（◆ 335 §3.1–3.2） |

**关键事实：这整套代码只在 compress_pr 里**（58 个组件排除性扫描，其余全 0 命中，◆ 335 §4.1）；rtos.bin 里连 `MC8223X` 字符串都是 0 命中。SD/FAT 栈也在 compress_pr 自己内部，盲刷不依赖 Linux（◆ 335 §4.4）。

### 2.2 能恢复哪些 program——335 §⑤ 边界表（原文引用）

> 「**loader1 / program#0(rtos) / compress_pr 自身砖 → 不能救**」（335 §①）

| # | 写坏的东西 | 新判定（335 §⑤ 原文） | 依据 |
|---|---|---|---|
| 1 | loader1 / bootmon | **不能救**（不变） | 通道在 compress_pr 内，loader1 必须先跑 |
| 2 | **program #0 `rtos.bin`** | **不能救**（不变） | 「RTOS 内核不起来，compress_pr 无从执行」 |
| 3 | compress_pr（头/尺寸/载荷坏） | **不能救**（不变，本次指令级实证） | 「通道就是 compress_pr 的代码」 |
| 4 | program #2 ~ #7（uboot / kernel / dtb / rootfs0 / rootfs1 / image7） | **能救** | RTOS 与 compress_pr 不依赖它们；loader1 对读到的内容不做完整性校验 |
| 5 | postboot1 ~ postboot5 | **能救** | 同上 |
| 6 | eep_* / 资源类组件 | **能救** | 整包重刷即恢复；⚠️ mode=3 会抹每机校准 |
| 8 | program 头/尺寸字段坏到 loader1 解析失败 | **不能救** | loader1 解析失败即 `b .`，RTOS 起不来 |

> 335 §⑤ 一句话表述（原文）：**「只要 loader1 → program#0(rtos) → compress_pr 这三级引导链任何一级完好到能跑到 compress_pr 的启动任务，盲刷就活着，它下游的一切都能救；这三级本身任何一级坏了，通道就不存在。」**

补充两点（335 §⑤ 前提 + 338）：
- mode=2 官方 `.upd` 是整包（含 loader1/program/compress_pr/postboot/eep 全部 58 组件）——**只要通道还活着，一次 `MC8223X.upd` 能把 loader1/rtos.bin 也刷回原厂**。
- 验签仍然生效：盲刷与菜单更新共用引擎与 ECDSA P-256 + K32 密钥表，「盲刷只能刷回合法签名的官方固件，不是改机后门」（◆ 335 §3.5）。唯一的自定义包入口是 `eep_fix+0x1801A` policy 位跳签（◇ `<workdir>\analysis\topics\boot-firmware\README.md`、396；**未动态验证 ○**）。

### 2.3 rtos.bin 写坏是否可恢复：**软件不可救**

- RTOS 坏 → compress_pr 不被解压运行 → `0x73F0AC` 盲刷点从未执行 → 通道不存在（◆ 335 §4.3/§⑤ 表第 2 行）。
- 兜底只剩：NAND 编程器整片回写（前提：**改前**拆机读出含 OOB/FTL 的完整 raw dump，282 §④路径 B）或第二台机身/返厂。
- 现状（282 §⑤/⑧、H1-OH §六.2）：完整物理 raw dump **没有**，NAND 型号/封装未知；红线「不碰真机 NAND」仍有效。

### 2.4 写入层面的隐藏风险：擦除块共享（338 §③.5，335 没提）

> 「U-Boot 起点 0x1A5C00：与 #0 rtos 尾共处一个 128 KiB 逻辑块……如果写入器直接擦除/重写整块，或断电发生在边界块：#0 rtos 尾被擦 → RTOS 起不来 → **不可救**」（◆/338 §③.5 原文，绝对逻辑块号 block 17）

⇒ 任何「写 program 修 U-Boot/kernel」的操作都可能连带带坏 rtos.bin；反过来，**换 rtos.bin 本身也必然触碰它与 U-Boot/kernel 的共享块**，写入器必须做块级 read-modify-write 且防断电（◇ 由 338 §③.5 机制推出）。

---

## ③ rtos.bin 在 flash 的位置/大小

| 层 | 位置 | 大小 | 出处 |
|---|---|---:|---|
| UPD 包内 | 记录 5 `program` @绝对偏移 `0x21800` | 46,923,776 B | ◆ 09d §2.3 |
| program 组件内 | 子镜像 #0 @`0x200`（start_sector=1，0xD2D 扇区）；alt `0x5FF/0x72F` | 1,726,976 B（0x1A5A00） | ◆ 09d §2.5 |
| **NAND 逻辑地址** | **`0x80000 + 0x200 = 0x80200`，到 `0x225BFF`**（紧邻 U-Boot @`0x225C00`） | 1,726,976 B | ◆ 09d §2.4 换算 |
| DRAM 加载 | `0x4_0F926000`–`0x4_0FACBA00`（1.65 MiB，96.4% 页活跃） | 1,726,976 B | ◆ 437 §〇/265 |
| 运行期邻接 | BSS `0x4_1464EE20`（54.92 MiB）· TCB 池 `0x4_17D7D2B0` · 栈区 `0x4_17E64810–0x4_19133810` · app `0x4_1CA36000` · compress_pr 暂存 `0x4_2D0E0000` | — | ◆ 437/248/282 |

> 参照系：loader1 @NAND `0x0`（131,072 B）；compress_pr @NAND `0x2D40000`（16 MiB）。换 rtos.bin 的写入面 = `0x80200–0x225C00` 这 1.65 MiB，但它嵌在整个 46.9 MB `program` 组件里——按现有更新器口径，写 program 是整组件写（282 §⑦「注意：program 的写入也不是'只写 309 KB'」）。

---

## ④ U-Boot 是谁放进 DRAM 的；CPU_ON 入口从哪来

### 4.1 结论（◆，`<workdir>\analysis\295-非破坏性SD运行系统的可行性.md` §⑤ 闭环）

> 「loader1 **预载**了 U-Boot 到 DRAM，但**没有执行**它；执行是由 compress_pr 发起的。」——loader1 读 program 表后按 T1 把 8 个子镜像**全部** DMA 进 DRAM（含 U-Boot @`0x4_00180000`、kernel gzip @`0x4_00200000`、DTB @`0x4_01290000`、rootfs0/1），随后只启动 RTOS（core0–2）。

### 4.2 CPU_ON 的完整证据链（◆ 静态指令链；真机逐毫秒时序 ◇）

```
compress_pr boot task 0x11CB682A8
  → bl 0x11D208A10
      ├ bl 0x11DA38F70(1)               ; 打开/选择存储（◇ 参数形态推断）
      ├ bl 0x11DA39030(?, 4, sp+0x10)   ; 读 4 扇区 = 2 KiB = program 表 T1（◇ 同上）
      ├ ldr x0,[sp,#0x50]               ; 表+0x40 = entry2.load = U-Boot 0x4_00180000
      ├ ldr x1,[sp,#0x90]               ; 表+0x80 = entry4.load = DTB   0x4_01290000
      └ bl 0x11D3D6EA0                  ; CPU_ON 包装（entry、context 均须非零）
            smc #0  (x0=0x84000003, x1=3, x2=entry, x4=context)
  → EL3 派发器 0x820BE24（x0←x2 entry）/ 0x820BE84（x1←x4 context）
  → bl 0x8201D84(entry, context)：写 SRAM 0x084001F8=U-Boot entry、0x084001F0=context（仅此两处 str）
  → 0x820B468: ldr x0,[0x84001F8]; ldr x1,[0x84001F0]; bl 0x820B3D0 → eret，core3 进 U-Boot @0x4_00180000
```

- compress_pr 全镜像只有 3 条 `smc #0`：`0x11CF4347C`=CPU_OFF、`0x11D3D6E94`=SYSTEM_OFF、`0x11D3D6EF4`=**CPU_ON(0x84000003)**（◆ 295 §5.2(4)）。
- **入口地址来源 = program 表 T1 本身**：app 自己读 NAND 表取 entry2.load/entry4.load；151 已证**程序表没有被复制进任何其他镜像**（其它镜像只含表自身两字），所以这个来源是 flash 里的 T1，不是内存副本（◆ 295 §5.2(5) + 151 §验证）。
- `0x084001F8/0x084001F0` 两槽只由 PSCI CPU_ON 路径写——loader1 冷启动阶段不写（◆ 295 §5.2(3) 扫描）。
- 440 的实测旁证：把 `SMU_AllocMemory` 打成永远失败后，应用**照样**走到 CPU_ON(3) 拉起 U-Boot/Linux（◆ 440 §⓪）——CPU_ON 在 boot task 早期，不依赖应用初始化成功。

### 4.3 口径修正史（避免再引用旧说法）

| 旧说法 | 修正 | 出处 |
|---|---|---|
| 268 §2.2「loader1 并行放 RTOS 和 U-Boot」 | loader1 预载两者，执行顺序 RTOS 先、U-Boot 后；core3 由 compress_pr CPU_ON 释放 | 295 §5.3 |
| 387 §48「U-Boot/kernel/DTB/rootfs 由 compress_pr 的五个 loader 从 program 表读出」 | 与 282/09d/295 的指令级证据冲突：**loader1 一并 DMA 全部 8 子镜像**；compress_pr 只补一次表读取用于取 CPU_ON 参数 | 282 §2.1、09d §3.3、295 §⑤ |
| 236-a §5.1「core3 跑 RTOS 的 WFE 停放」/「两种解释都成立」 | RTOS 入口的 core3 分支是不达死路径；core3 从未进 RTOS | 295 §⑤、236-a §5.1 注 |

---

## ⑤ loader1→rtos.bin 交接时的 EL3/TZASC 状态

### 5.1 EL3 侧交接时已配好什么（◆ 09d §3.2 + 253 §5.3 + 236-a §4）

| 寄存器/资源 | 值 | 写入点 |
|---|---|---|
| SCR_EL3（S-EL1 路径，core0–2 进 RTOS 用） | `0x400`（NS=0） | `0x0820040C` |
| SCR_EL3（非安全交接路径） | `0x531`（NS=1, HCE=1, RW=1） | `0x082003C0` |
| SPSR_EL3（S-EL1 路径） | `0x3C5`（EL1h + DAIF 全屏蔽） | `0x08200410` |
| SPSR_EL3（主交接路径） | `0x3C9`（EL2h + DAIF）——09d 更正 236-a 的「eret 到 EL1h」 | `0x082003E0` |
| ELR_EL3 | S-EL1 路径：`[0x08200448]` = **0x08400200（SRAM stub）**，stub 指向 RTOS 入口（`0x08201DF4` 写入）；非安全路径 = 下一级入口 | 253 §5.3 / 295 §5.2(2) |
| HCR_EL2 | `0x80000000` | `0x08200428` |
| VBAR_EL3 | `0x0820C800`（stub 槽 0x0820C480–0x0820C800 之后） | `0x082000F4` |
| CNTFRQ_EL0 | `0x016E3600` = 24 MHz（U-Boot/Linux arch timer 基准，stub 也可直接用） | `0x082003A4` |
| SP_EL3（每核） | 0x0840D190 / 0x0840D590 / 0x0840D990 / 0x0840E190 | 0x082002A0 字面量表 |
| SCTLR_EL3.M=0 | EL3 全程无 MMU、地址即 PA | 0x082000A0 |

- 投核判据是 `mpidr & 3`（◆ 0x08200124）：core1/2 → `0x08200290 → 0x08200408`（S-EL1）；core0 先跑 main（留在 EL3），main 收尾也走 `0x08200408` 同一入口进 S-EL1；core3 走 `0x08200248` 魔数路径（冷/热判别），最终被 CPU_ON 释放进 U-Boot。⇒ **RTOS 三核全部以 S-EL1 身份开始执行，交接瞬间 SCR_EL3.NS=0 已设好**（◆ 253 §5.3 + OH-L2 439 §1.1）。
- 口径差（低风险未决）：S-EL1 路径 ELR 的来源，253/295 读作 SRAM stub `0x08400200`，09d 表写 `[0x08400040]`——两处均为 loader SRAM 内的 stub/槽，机制一致，精确槽位待一次反汇编复核（○，不影响结论）。

### 5.2 DRAM 侧：loader1 只做 PHY 训练，墙不归 loader1 配

- loader1 阶段完成 DDR PHY 训练（quickboot/fulltraining/exit_retention 三路径字符串 ◆ 236-a §4.4），训练结果 save 函数写 `0x4_80000000`（◆ 251 §7.1）——**说明墙在 loader1 阶段已生效且 loader1（EL3/安全侧）可写安全半区**。
- 但 243 全量 MMIO 扫描（352 地址、767 次访问）证明 **loader1 不编程 DRAM 控制器的 rank/size/地址解码**（◆ 251 §6.1）；解码/容量上限来自 Boot ROM/strap/PHY 配置块（◇ 251 §6.3 候选 A/B）。
- 物理定论（◆ 251 §7）：颗粒 8 GiB（2×4GB LPDDR4X-4266，拆机）；可用 6 GiB；NS 视角只见 `0x4_0–0x4_7` 2 GiB，`0x4_8–0x4_F` 安全半区 NS 一读即 ERR，`0x5_0–0x5_7` 假值区、`0x5_8–0x5_F` 无解码（⚠️ OH-L2 439 §6.4 用 HIDRAM 发现固件往 `0x5_EC…` 写自指 PFN 尾标，提示 `0x5_8+` 可能是安全 DRAM 而非无解码——与 251 冲突，**○ 未决**，两边都不影响「NS 拿不到」的结论）。

### 5.3 TZASC：诚实负结果（◆ `<workdir>\analysis\254-安全世界读取方案.md` §4）

> 「TZASC 的诚实答案：**没找到。** loader1 的 352 个 MMIO 地址里没有 TZASC/TZC 寄存器……bootmon_27_full.bin / U-Boot / kernel / RTOS / compress_pr 里 TZASC/TZC 字符串 **0 命中**。它要么在 Boot ROM 里配好、要么是 DRAM 控制器/NoC 里的硬件防火墙。**但边界本身是硬的：`0x4_80000000` 第一次 0x48 读就 ERR。**」（254 §35 行原文）

⇒ 对换 stub 的含义：**交接时墙已在位、且没有任何可改镜像能改它**。stub 以 S-EL1 运行，天然继承「安全侧可见全 8 GiB（映射意义上）、NS 侧 2 GiB」的世界观；stub 若想动墙，没有入口（439 §⑤ 表：TZASC 改 region ❌ 找不到入口）。
⇒ 全镜像 0 个 TEE/DRM/TZASC 字符串 + RTOS 代码/BSS 全在墙下且 NS 可读（0x48 实测）——这个 TZ 的作用是**媒体数据分区**，不是把 RTOS 关保险箱（◆ 254 §2、OH-L2 439 §①）。

---

## ⑥ 可行性与变砖风险评估（基于①–⑤的推断，全部标 ◇/○）

### 6.1 启动机制上可行（◇，由 ◆ 事实导出）

| 替换要满足的条件 | 事实支撑 |
|---|---|
| 镜像落在 `0x4_0F926000`，entry=load | T1 #0 照旧即可，loader1 DMA 后直接跳 |
| 无需容器/压缩/签名 | 启动链无校验（①§1.5）；rtos.bin 本来就是裸镜像 |
| S-EL1 环境 | SCR/SPSR/HCR/CNTFRQ/VBAR/SP_EL3 loader1 全配好（⑤§5.1）；stub 进入时 MMU 关、DAIF 屏蔽，需自己建页表或恒等映射（参照 rtos.bin stub：页表 `0x4_0FBD0000`，420） |
| 三核并发 | loader1 把 core0–2 都投进同一入口；mpidr&3 自行分核（rtos.bin 原生做法可照抄） |
| 拉起 Linux | stub 自己发 `smc 0x84000003, x1=3, x2=0x4_00180000, x4=0x4_012900000`（或读 T1 取 entry2/entry4，机制与 compress_pr 相同，④）；EL3 侧 PSCI 处理与 RTOS 无关，照常工作（◆ 295 §5.2(3)：槽由 EL3 写，与谁发 CPU_ON 无关） |
| 内存 footprint | stub 只需覆盖原 RTOS 镜像 1.65 MiB（0x4_0F926000–0x4_0FACBA00）；BSS/TCB/栈（54.92+0.16+18.8 MiB）是 T-Kernel 的运行期需求，stub 不复刻即释放——但**不能把它们划进 Linux DTB**，除非确认 loader1/EL3/U-Boot 不碰（437 的洞 B/洞 E 账本可复用；洞 E 0x4_19133810–0x4_1CA36000 实测 0 页被写） |

### 6.2 功能断层（决定 stub 形态）

1. **盲刷通道**：stub 若不解压+运行 compress_pr，`0x73F0AC` 永不执行 → **SD 救砖通道永久消失**（②§2.3）。缓解形态：stub v1 做「最小 RTOS」——只复刻 282 §2.4 那段 LZ4 loader 语义（校验 packed/解压/长度三步 ≈ 30 条指令级别）+ 启动 compress_pr 入口，让应用链与盲刷原样活着；这要求提供 app 依赖的最小 T-Kernel SVC 面（434：52 个标准 T-Kernel SVC + 342 直接函数 + 1 页共享数据；H1 已命名全部 52 SVC）——**是「月级」兼容层，不是「125–500 人年」的全栈替换**（◇，434 判决的口径收窄）。
2. **睡眠/关机/深睡**：CPU_OFF/SYSTEM_OFF/SYSTEM_RESET 走 EL3，与 RTOS 无关；但深睡唤醒的 retention 路径、`0x4_0008_0C08` 魔数写回者、RTOS 侧的电源序列都随 rtos.bin 消失（○，236-a §⑫ 未闭环项）。
3. **ICC/ICSM/exmem 通道**：loader1 的 T2 描述块（`0x4_AC000000`）照常写好（◆ ④§4.1），Linux 驱动仍能拿到 buf/sync/video/audio 地址；但 IPCU 对端语义（RTOS 侧任务）没了——OH 侧如果按 440 的 L2 方向（app 退化）影响有限。

### 6.3 变砖风险矩阵

| 动作 | 失败后果 | 可恢复性 | 等级 |
|---|---|---|---|
| DRAM 内易失投桩（EL3 stub / 0x48 通道改内存），不动 NAND | 挂死/重启 | 拔电即恢复 | 🟢 |
| 模拟器替换 rtos.bin 验证 | 无真机风险 | — | 🟢 |
| 写 program 组件（含新 rtos.bin）成功、stub 行为正确 | 成像/通道取决于 stub 形态 | 若 stub 保持 compress_pr 链活着 ⇒ 官方 `.upd` 可整包刷回（②§2.2 前提） | 🟠 |
| 写 program 断电/边界块未 RMW | rtos 尾被擦（block 17 共享）或 program 头坏 | **软件不可救**，只剩编程器（②§2.3/2.4） | 🔴 |
| stub 语义 bug（死循环/异常向量缺失） | 卡死在 S-EL1，compress_pr 不运行 | 同上：盲刷死 ⇒ 编程器 | 🔴 |
| Boot ROM 拒绝（仅当顺带改 loader1 时才相关） | — | — | 与本任务无关 ○ |

### 6.4 建议的落地顺序（◇）

1. 模拟器全链验证：用现成 s5m2-emulator 替换 rtos payload，验证 stub→CPU_ON(3)→U-Boot→Linux；
2. 真机易失验证：EL3 投桩通道已真机验证过（385 读桩、430 v4 安全桩），把 stub 投进 DRAM `0x4_0F926000` 前先确认 loader1 跳过标志路径（282 §⑨7 `[desc+8]` 机制可让 RTOS 跳过重解压，○ 未利用）；
3. NAND 写入前置条件（H1-OH §六红线不放松）：完整 raw dump + 编程器回写演练 + 第二台机身；
4. stub 形态决策先于写 NAND：**不做兼容层 ⇒ 接受盲刷通道永久消失**；做兼容层 ⇒ 先复刻 LZ4 loader + 52 SVC 最小面。

---

## ⑦ 待证项

| # | 未决点 | 现状 | 建议查法 |
|---|---|---|---|
| 1 | Boot ROM 是否验 loader1 | ○（236-a §3.3 两种可能；282 §⑨8） | 与换 rtos.bin 无关，不动 loader1 就不受影响 |
| 2 | S-EL1 交接 ELR 槽位（0x08400200 vs [0x08400040]） | ○ 口径差（253/295 vs 09d） | 反汇编 loader1 0x08200408–0x08200448 一段即可定 |
| 3 | T1 #0 的 alt_start/alt_count（0x5FF/0x72F）如何被消费 | ◇ 未反汇编（09d 未决 1） | 反汇编 main 的 DMA 循环对 alt 字段的分支 |
| 4 | `0x11DA38F70/0x11DA39030`「读表」语义 | ◇ 参数形态推断（295 §5.2(5)） | EL3 投桩动态跟踪 app boot task |
| 5 | `0x5_8–0x5_F` 是安全 DRAM 还是无解码 | ○（251 与 OH-L2 439 §6.4 冲突） | EL3 桩安全侧读一次 `0x5_EC18C000`（风险与判据 439 §6.4 已写明） |
| 6 | policy=1（eep_fix+0x1801A）跳签后自定义包能否真被引擎接受 | ○（topics README；QEMU 写页日志未跑） | 268/266 的 QEMU upd 通道补写缓冲回调 |
| 7 | 深睡/热启动路径对 RTOS 的依赖面 | ○（236-a §⑫） | 换 stub 前不碰 suspend；列为兼容层二期 |

## ⑧ 建议下一步

1. **先做 ⑦.2 的一次反汇编**（定 ELR 槽位）+ 模拟器 rtos 替换实验——两者都零真机风险，直接把 ①/④ 从静态升级为动态证据。
2. stub 形态走「最小兼容层」路线（保 compress_pr 链 ⇒ 保盲刷通道），工作量评估引用 434 的控制面清单，不再引用 387 的 125–500 人年全栈口径。
3. 真机 NAND 写入仍然被 H1-OH §六红线封锁：在 raw dump + 编程器前置条件满足之前，本报告的所有结论只支持「DRAM 易失投桩 + 模拟器」两种实验形态。

---

## 附：本报告引用清单（全部只读检索）

- `<workdir>\analysis\335-S5M2X盲刷救砖通道验证.md` §①②③④⑤⑥（救砖边界原文、0x988710/0x7D12C0/0x73F0AC、验签）
- `<workdir>\analysis\338-SD启动与救砖路径全面复盘.md` §③.5（擦除块共享）、§⑤（表）
- `<workdir>\analysis\282-compress_pr变砖的恢复方案.md` §②③⑤⑦⑨（loader1 装载序列、RTOS LZ4 loader、无校验、描述符 0x4_00080100）
- `<workdir>\analysis\290-恢复原理深挖.md` §2（读失败无重试）
- `<workdir>\analysis\295-非破坏性SD运行系统的可行性.md` §①⑤（启动链、CPU_ON 证据链与旧口径修正）
- `<workdir>\analysis\236-a-上电时序.md` §③④⑤⑫⑬（Boot ROM 验签两可能、按核分发、DDR 训练、T2、三核握手）
- `<workdir>\analysis\443-data\09d-boot\section_r3.md` §2–§4（T1/记录逐字段、EL3 寄存器表、U-Boot 头/env、未决清单）
- `<workdir>\analysis\443-data\01-container-boot\section.md`、`443-data\CANON.md`（program 无 checksum/签名、VA/PA 口径）
- `<workdir>\analysis\251-DDR训练结果解析与8GiB定论.md` §⑥⑦（loader1 不编程 DRAM 解码、8 GiB 定论）
- `<workdir>\analysis\253-DRAM可访问地图重绘.md` §5.3（EL3 投核代码逐指令）
- `<workdir>\analysis\254-安全世界读取方案.md` §4（TZASC 诚实负结果原文）、§2（媒体数据分区定性）
- `<workdir>\analysis\419-Linux内存窗口扩容可行性.md` §表（RTOS 区域与洞 A）
- `<workdir>\analysis\437-RTOS内存上限与真空区回收.md` §〇①（RTOS 75.5 MiB 足迹、洞 B/E）
- `<workdir>\analysis\128/132/136/140/151/420/424/434/443` 各报告（rtos.bin 结构/基址/程序表不复制/SVC 面画像）
- `<workdir>\OH-L2\reports\439-安全世界身份与安全半区实测.md` §①⑥⑦（S-EL1 身份、0x5 区冲突）
- `<workdir>\OH-L2\reports\440-L2突破-Linux拿到1561MiB.md` §⓪②⑥（SMU 池归属、CPU_ON 照常、恢复通道必须保留的提醒）
- `<workdir>\OH-L2\patch\PATCH.md`（compress_pr 容器字节布局、noalloc 补丁）
- `<workdir>\HANDOVER\H1-OH.md` §二/§六/§八（红线、439/440/441 迁移口径、248 MiB 天花板旧账）

*报告完。*

# rtos-replace-3：compress_pr 的 CPU_ON 调用点逆向 —— 自写最小 app 直接 PSCI CPU_ON(3) 拉起 Linux 的信息缺口评估

> 材料与口径
> - 对象：`<workdir>\work\compress_pr_app.bin`（36,160,000 B = 0x227C200，VA 基址 0x11CA36000，VA = 0x11CA36000 + 文件偏移；PA = VA + 0x3_00000000）
> - 方法：对齐 4 字节词全量扫描 HVC/SMC 编码族 `(w & 0xFFE0001F) ∈ {0xD4000002, 0xD4000003}`（含任意 imm16）+ 原始字节模式 `03 00 00 d4` / `02 00 00 d4` 计数；命中点 ±64 条指令 capstone 窗口反汇编；全镜像 BL/B 目标反查；字面量池读取。脚本：`<workdir>\OH-L2\scripts\scan_smc_hvc.py`、`dis_smc_wrappers*.py`、`dis_orchestrator.py`、`dis_smc_helpers.py`、`dis_app_head.py`、`dis_app_entry.py`、`scan_final.py`；原始窗口 dump：`<workdir>\OH-L2\scripts\_smc_scan_out.txt`
> - 引用 `<workdir>\analysis\` 报告一律带全路径；◆=实测/反汇编证实，◇=高置信推断，○=未闭环

---

## 1. 结论摘要

compress_pr 全镜像**只有 3 条 `smc #0` 指令、0 条 hvc**（对齐字节模式 `03 00 00 d4` 恰命中 3 处，`02 00 00 d4` 对齐命中 0 处）。三处全部走 **PSCI SMC32 约定**：CPU_OFF `0x84000002`、SYSTEM_OFF `0x84000008`、CPU_ON `0x84000003`——**没有** 0xC3000003/0xC3000002。CPU_ON 的目标核号在包装函数里**硬编码为 3**，入口地址来自调用者参数（冷启动路径从 NAND 描述符 id=4 的 +0x40 读出，旁证值 = U-Boot 0x4_001800000），context 来自描述符 +0x80（旁证值 = DTB 0x4_012900000）；另有第二个调用点用**硬编码入口 0x4_00080C00**（suspend/warm 握手路径）。写一个几百行的最小 app 在**寄存器级**信息上已经够用（x0=0x84000003, w1=3, x2=入口, x4=context），但有 4 块缺口：context 传参的真实通路（x3 还是 x4）、U-Boot/DTB 常量的真机闭环、0x0D154044 bit3 门控的语义、以及"从零替换 rtos.bin"时的 MMU/栈/三核处置。整体置信：◆ 主体（高），缺口处 ○。

---

## 2. ① SMC/HVC 调用点清单

字节模式统计（◆）：

| 模式 | 对齐命中 | 非对齐命中（数据） | 真指令 |
|---|---|---|---|
| `03 00 00 d4`（SMC #0） | **3** | 14 | 3 条 |
| `02 00 00 d4`（HVC #0） | **0** | 195 | **0 条** |

另有 5 个对齐词匹配 SMC/HVC 编码族但 imm16≠0（0x11e9edb50/0x11ea84b34/0x11e3dee18/0x11e3e53e8/0x11e82ef1c/0x11e9e9a88/0x11ea7a648/0x11ea987ac），窗口反汇编全部失败或解出乱码，hexdump 证实为高熵数据/查找表（如 0x11e3dee18 处 u16 表以 02d4 结尾的重复项）——数据误命中，非指令（◆）。

三条真 SMC（◆）：

| # | SMC 指令 VA | 文件偏移 | function ID | x0 装载指令 | 所在包装 | 调用者 |
|---|---|---|---|---|---|---|
| 1 | `0x11cf4347c` | 0x50d47c | `0x84000002` CPU_OFF | `0x11cf43470 mov w1,#2` → `0x11cf43474 movk w1,#0x8400,lsl #16` → `0x11cf43478 mov x0,x1` | `0x11cf43470..7c`，无参，smc 后无代码 | 经 veneer 表数据指针 `0x11d3c2218` → thunk `0x11d3c1710: b 0x11cf43470` 间接到达 |
| 2 | `0x11d3d6e94` | 0x9a0e94 | `0x84000008` SYSTEM_OFF | `0x11d3d6e84 mov w3,#8` → `0x11d3d6e88 movk w3,#0x8400,lsl #16` → `0x11d3d6e8c mov x0,x3` | `0x11d3d6e84..98`；`mov x1,x2` 把传入 x2 直通（PSCI SYSTEM_OFF 忽略 x1） | `bl 0x11cf43198`、`bl 0x11cf431b8`（同一关机策略函数，调两次，第二次后 `b .` 自旋） |
| 3 | `0x11d3d6ef4` | 0x9a0ef4 | `0x84000003` **CPU_ON** | `0x11d3d6edc mov w8,#3` → `0x11d3d6ee0 movk w8,#0x8400,lsl #16` → `0x11d3d6ee4 mov x0,x8` | `0x11d3d6ea0..fc`（见 §3） | 恰好 2 处：`bl 0x11d208a40`、`bl 0x11d208a94`（见 §4） |

要点（◆）：
- 三个 ID 都是 **SMC32**（0x8400_000x），与 `<workdir>\analysis\228-EL3入口与SMC触发方式.md`（§"smc 指令只有 3 条"表、行 303）记载一致——228 说 3 条，本次扫描独立复核为 3 条。
- CPU_ON 的入口参数 0x4_001800000 已超 32 位，但调用仍用 SMC32 ID——说明 EL3 monitor 对该 ID **读全量 64 位 x2**，是自定义语义，不是严格 PSCI（◇，依据 §4 常量旁证）。
- 全 app 无 HVC 指令；`<workdir>\analysis\228-EL3入口与SMC触发方式.md` 行 19 亦记载 SMC 仅 3 条。

CPU_ON 包装函数 `0x11d3d6ea0..0x11d3d6efc` 全文（◆）：

```
0x11d3d6ea0  mov  x3, x0          ; 保存 arg0 = entry
0x11d3d6ea4  mov  x5, x1          ; 保存 arg1 = context
0x11d3d6ea8  cmp  x0, #0          ; entry==0 && context==0 → 返回 2（参数无效）
0x11d3d6eac  ccmp x1, #0, #4, ne
0x11d3d6eb0  mov  w6, #2
0x11d3d6eb4  b.ne 0x11d3d6ec0
0x11d3d6eb8  mov  w0, w6 ; ret
0x11d3d6ec0  adrp x0, 0x11d3d6000
0x11d3d6ec4  ldr  x0, [x0, #0xf00]      ; 字面量池 0x11d3d6f00 = 0x0D150000
0x11d3d6ec8  add  x0, x0, #4, lsl #12   ; +0x4000
0x11d3d6ecc  mov  w6, #0                ; 返回值预置 0
0x11d3d6ed0  ldr  w0, [x0, #0x44]       ; 读 0x0D154044
0x11d3d6ed4  tbnz w0, #3, 0x11d3d6eb8   ; bit3 置位 → 直接返回 0，不发 SMC
0x11d3d6ed8  mov  w7, #3                ; target_cpu = 3（硬编码）
0x11d3d6edc  mov  w8, #3
0x11d3d6ee0  movk w8, #0x8400, lsl #16  ; w8 = 0x84000003
0x11d3d6ee4  mov  x0, x8                ; SMC fn ID
0x11d3d6ee8  mov  x1, x7                ; x1 = 3（target）
0x11d3d6eec  mov  x2, x3                ; x2 = entry
0x11d3d6ef0  mov  x4, x5                ; x4 = context  ← 注意是 x4，不是 PSCI 标准的 x3
0x11d3d6ef4  smc  #0                    ; x3 = 调用者残留（调用者不设 x3）
0x11d3d6ef8  mov  w0, w6                ; 恒返回 0，SMC 返回值被丢弃
0x11d3d6efc  ret
```

- **门控 flag = 0x0D154044 bit3**（◆）：池字面量 0x11d3d6f00 存的指针 = 0x0D150000，+0x4044 与 `<workdir>\analysis\228-EL3入口与SMC触发方式.md` 行 200 记载的 EL3 dispatcher 检查地址（`0x0D154044`/`0x0C86A010` bit3）同址同位——app 与 EL3 共享同一开关（◇ 同一物理地址；依据：数值与偏移完全一致）。含义/置位者未闭环（○）。
- 0x0D150000 是 app 的共享全局区基址：全镜像有 **147 处**字面量池引用该指针（◆），区段在 app 镜像之外（见 §5）。
- SMC 返回值被 `mov w0,w6` 覆盖（恒 0），调用者的 `cbnz w0` 错误检查只在参数无效/门控早退时有意义——**CPU_ON 失败 app 不知道**（◆；与 `<workdir>\analysis\329-SD启动的相对安全路径.md` 行 305"失败时不重试"的记载一致）。

---

## 3. ② CPU_ON 的参数

### 3.1 冷启动调用者 `0x11d208a10`（唯一 BL 调用者 0x11cb682a8）

```
0x11d208a10  sub  sp, sp, #0x810
0x11d208a14  mov  w0, #1
0x11d208a1c  bl   0x11da38f70          ; (1,...) 取表/加锁
0x11d208a24  mov  w3, #0
0x11d208a28  add  x2, sp, #0x10        ; 0x800 B 描述符缓冲
0x11d208a2c  mov  w1, #4
0x11d208a30  bl   0x11da39030          ; 读描述符 record id=4
0x11d208a38  ldr  x0, [sp, #0x50]      ; = 描述符 +0x40 → entry
0x11d208a3c  ldr  x1, [sp, #0x90]      ; = 描述符 +0x80 → context
0x11d208a40  bl   0x11d3d6ea0          ; CPU_ON wrapper
```
（◆；与 `<workdir>\analysis\329-SD启动的相对安全路径.md` 行 79"读表后取栈 +0x50/+0x90（表 +0x40/+0x80）→ CPU_ON(3, U-Boot, DTB)"一致。）

`0x11da39030` 是双重载读取 API（◆）：`(1, 4, buf, 0)` = 读程序描述符 record id=4 到 0x800 B 缓冲；`(start, count, dest, 0)`（w0/w1 来自描述符内字段、x2=目的指针）= 按 (起始块, 块数) 读 NAND 到 DRAM。四个加载函数共用它：

| 加载函数 | 描述符字段 | 语义 |
|---|---|---|
| `0x11d2087e0` | dest=`+0x40`，(start,count)=`+0x50/+0x54` | 加载 **U-Boot 本体**到 +0x40（该地址同时是 CPU_ON 入口） |
| `0x11d2088c0` | dest=`+0x80`，(start,count)=`+0x90/+0x94` | 加载 blob 到 +0x80（该地址同时是 CPU_ON context） |
| `0x11d208930` | dest=`+0xA0`，(start,count)=`+0xB0/+0xB4` | 第 3 个 blob |
| `0x11d2089a0` | dest=`+0xC0`，(start,count)=`+0xD0/+0xD4` | 第 4 个 blob |

全部为 ◆（反汇编）。描述符数值本身在 NAND 表里，镜像内不可见——见 §6 常量旁证。

### 3.2 目标核号

硬编码 `mov w7,#3` 在包装函数内（0x11d3d6ed8，◆）——**任何调用者都拉核 3**，与用户上下文"CPU_ON(3) 拉起 Linux"一致。

### 3.3 入口地址：常量还是内存读？

- 冷启动路径：**从内存读**——NAND 描述符 id=4 的 +0x40 字段（◆）。旁证值 = **0x4_001800000**（U-Boot load 地址，见 §6 表）。
- 唤醒路径：**硬编码** 0x4_00080C00（见 3.5）。
- 没有任何路径把入口写成 .text 立即数常量（除唤醒路径的 movk 立即数 0x4_00080C00）。

### 3.4 context（二级信息）

- 冷启动：context = 描述符 +0x80（旁证值 = DTB 0x4_012900000）。**但注意寄存器通路**：包装函数把 context 放 **x4**、x3 保持调用者残留（实测 `mov x4,x5`，x3 未重载，◆）。标准 PSCI 的 context 应在 x3——EL3 monitor（0x08201D84）到底从 x3 还是 x4 取、或根本不用，**未闭环（○）**。这与 `<workdir>\analysis\329-SD启动的相对安全路径.md` 行 606 的悬案（"U-Boot 用内嵌 FDT 还是 CPU_ON 传入的 DTB"）相互印证：即使 context 传丢，U-Boot 也大概率用自己的内嵌 FDT 启动（◇）。
- 入口槽：`<workdir>\work\sdcardrun\boot_order_evidence.txt` §4 记载 core3 的 U-Boot 入口槽 `0x84001F8/0x84001F0` 只由 EL3 的 0x8201D84 写（◆ 指令级）。

### 3.5 第二个 CPU_ON 调用点（唤醒/warm 握手）

```
0x11d208a80  str  x30, [sp, #-0x10]!
0x11d208a84  mov  x1, #0xc00
0x11d208a88  movk x1, #8, lsl #16
0x11d208a8c  movk x1, #4, lsl #32      ; x1 = 0x4_00080C00
0x11d208a90  mov  x0, x1
0x11d208a94  bl   0x11d3d6ea0          ; CPU_ON(3, 0x4_00080C00, 0x4_00080C00)
```
（◆）其调用者 `0x11cb67f90` 先把 **0xDEADCAFEBEEF0001** 写到 **0x4_00080C08**（memcpy 经 PLT 0x11ca36d24 → 0x10F98F680），再 CPU_ON 核 3 到握手目标 **0x4_00080C00**。这与 `<workdir>\analysis\228-EL3入口与SMC触发方式.md` 行 207 的 SYSTEM_SUSPEND（0x8400000E）行为完全对应：EL3 把 x1 与 0xDEADCAFEBEEF0001 写到 0x4_00080C00/08（warm 握手区）（◆ 指令级，两侧独立反汇编互证）。冷启动路径则先把 0x4_00080C08 **清 8 字节零**（0x11cb68170..84，memset 经 PLT 0x11ca3625c → 0x10F98F9C0）再走加载+CPU_ON——防止核 3 误入 resume 分支（◇ 语义；`<workdir>\analysis\329-SD启动的相对安全路径.md` 行 296、`<workdir>\analysis\297-EL3投送与warmboot施工图.md` §4.1/§629 亦记载该握手区）。

### 3.6 调度上下文：boot orchestrator `0x11cb68040`

状态机（◆ 反汇编）：状态变量 `[0x1150CD520]`（池 0x11cb683c0）；orchestrator 经函数指针表（0x11d1a29b0 一带 8 字节指针数组）被注册/调用（◆ 表内有指针，具体注册者未闭环 ○）。
- state 0：直接返回；
- state 1/2（主流程）：读 `[0x115d5fef0+0x3e0]` bit6（`0x11d22d250`，"环境就绪"标志，语义 ◇）→ 置位走 §3.5 唤醒路径并返回；清零走 §3.1/3.3 冷启动：清 magic → 4 个 blob 按版本计数器缓存加载（计数器槽 PA：`0x4_041FFFFC`/`0x4_0129FFFC`/`0x4_0169FFFC`/`0x4_036FFFFC`，与描述符 id=4 旁证 u16 版本号比对，命中即跳过重读，◆）→ CPU_ON(3, d+0x40, d+0x80) → 读 **VA 0/VA 4** 两字做 sanity（期望 0x58000040 / 0xD61F0000，即 DRAM 基址处的 `ldr x0,[pc,#8]; br x0` 二级跳转桩）——但 cmp 结果只喂给空 log 桩，**无分支**，纯检查残留（◆）。注意：`ldr w1,[x0]` x0=0 能执行 ⇒ **VA 0 在 app 地址空间已映射**（VA 0 → DRAM 基址 0x4_00000000，低窗映射 ◇）。
- state 3/4/5：部分重载与日志路径（0x11cb67cd0/0x11d2089a0 部分链路/0x11cb67d30）。

---

## 4. EL3 侧消费（闭合 CPU_ON 的另一半）

来自 `<workdir>\analysis\228-EL3入口与SMC触发方式.md` 行 200（◆ 指令级）与 `<workdir>\work\sdcardrun\boot_order_evidence.txt`（◆）：
- dispatcher `0x0820BE7C`：`0x84000003` 且 `x1==3`（无 cluster 位）→ `bl 0x08201D84` 直接启动；x1 带 cluster 位（低 8 位=3）→ 查 `0x0D154044`/`0x0C86A010` bit3、入口存 `0x0840C178`；低 8 位≠3 → 返回 -2；条件不满足 → -4。
- 0x8201D84 把 U-Boot 入口写进 core3 槽 `0x84001F8/0x84001F0`。
- **app 发 CPU_ON 用的是 x1==3 纯核号路径**（w1=3，无 cluster 位）——该路径按 228 的记载**不经过 bit3 门控**；bit3 门控是 app 侧包装自己的保险（◇）。

---

## 5. ③ 已知的 app 入口 ABI（255/260/lz4_pr.py 及相关报告盘点）

### 5.1 三份指定材料各记载了什么

| 材料 | 记载内容 | 等级 |
|---|---|---|
| `<workdir>\work\upd_tools\lz4_pr.py` | **容器格式**：0x000 u32 原始大小（0x0227C200=36,160,000）、0x004 u32 压缩大小、0x008..0x7FF 全零（无块表/魔数/校验）、0x800 起单一裸 LZ4 块；LZ4HC level 12 重压 byte-identical。**不含入口 VA/MMU/栈信息** | ◆ |
| `<workdir>\analysis\255-SMU内存分配完整解析.md` | 全篇为 SMU 分配器内部（1000 槽×648B、entry 字段表、smu_id=指针|refcount<<56）。**无入口 ABI** | ◆ |
| `<workdir>\analysis\260-8GiB实际占用审计.md` | **VA→PA 偏移 +0x3_00000000**（行 114）；RTOS 页表覆盖 0x4_00000000–0x7_00000000（24×512MiB=12GiB，行 111）；RTOS 镜像 0x4_0F926000–0x4_0FACBA00（行 289）；RTOS 启动 stub 字面量：栈顶 0x1_14660000、每核栈顶 0x1_14670000/68000/69000、**T-Kernel 入口 0x1_0F938020**（行 269–272）；compress_pr=PA 0x4_1CA36000/34.48MiB（行 306）；compress_pr 数据段推断 0x4_11E4C020 附近（行 289 ◇）；未解释区 0x4_17D3A5F0–0x4_1CA36000（行 315 ○） | ◆/◇ |

### 5.2 其他报告与本轮反汇编补充的入口 ABI

- **入口 VA**：`<workdir>\analysis\290-恢复原理深挖.md` 行 377——app 入口 = 镜像 **+0xBB0280**（VA `0x1_1D5E6280`），"镜像本身没有入口头/校验头；RTOS 直接按固定偏移跳"（◆）；`<workdir>\analysis\443-data\01-container-boot\section.md` 行 280 同。
- **入口函数本体**（本轮反汇编，◆）：`0x11d5e6280: str x30,[sp,#-0x10]!; bl 0x11ca36148; bl 0x11ca36158; mov w0,#0; ret`——两个调用都落到文件头的**全 cache 清理函数**（0x11ca36148: `mov w10,#0; b 0x11ca36000`＝DC CISW 变体；0x11ca36158: `mov w10,#2; b 0x11ca36080`＝DC CSW 变体；本体为 CLIDR/CCSIDR 循环 + `dsb sy; ret`）。**入口只做缓存同步并返回 0**，不是带参的 main。
- 文件头 0x11CA36000 就是这个缓存清理函数本体（◆）——所以"VA=0x11CA36000+文件偏移"成立，但偏移 0 不是业务入口。
- **任务模型**：`<workdir>\analysis\377-RTOS底层机制与软件注入.md`——库式 T-Kernel，内核与任务同处 EL1、无用户态隔离；508 任务入口 416 个在 compress_pr、92 个在 postboot 窗口（`<workdir>\analysis\248-508个TCB的真机实测数据.md` 行 934、96：`+0x28`=入口 PC，真 SP 在 `+0x120`）。业务任务由 app 内的注册表驱动（本轮在 0x11d1a29b0 一带见到 orchestrator 的函数指针表条目，◆ 表存在，注册时机 ○）。
- **地址窗口**（◇，由 260 + 本轮证据合成）：高窗 VA `0x1_00000000+X` ↔ PA `0x4_00000000+X`（+0x3_00000000，app 代码/数据）；低窗 VA `0x0_xxxxxxxx` ↔ PA `0x4_0xxxxxxx`（app 全局共享区 0x0D150000、VA 0 可读、EL3 旗标 0x0D154044 同址）。
- **app 镜像外的数据区**（◆ 本轮证据）：PLT/导入区 0x10F9xxxxx（落在 RTOS 镜像 0x1_0F926000–0x1_0FACBA00 内——app 经 RTOS 导出表调服务；PLT 例：memcpy 0x11ca36d24→0x10F98F680、memset 0x11ca3625c→0x10F98F9C0）；全局共享区 0x0D150000（147 处池引用）；状态变量 0x1150CD520；版本号 u16 0x10F936000。**这些区域都不在 36MB 文件内**——app 落地时 RTOS 已把它们映射/清零好。
- **loader1→RTOS 交接状态**（`<workdir>\work\sdcardrun\boot_order_evidence.txt` §3，◆ 指令级）：0x8201DF4 把 RTOS entry 写 `0x8400200`；0x8200408 序列：`scr_el3=0x400`（RW=1 AArch64，NS=0 secure）、`spsr_el3=0x3c5`（EL1h，DAIF 全屏蔽）、`elr_el3=*(0x8400448)`、`hcr_el2=0x80000000`、`cntvoff=0`、`eret`——这就是"从零写 rtos.bin"拿到的真实交接状态。loader1 把 {unpacked,packed,mode} 写描述符 `0x4_00080100`（`<workdir>\analysis\282-compress_pr变砖的恢复方案.md` 行 43/601、297 行 628 ◆），compress_pr 压缩载荷被 loader1 读到 `0x4_2D0E0000`（`<workdir>\analysis\292-成果总览.md` 行 157 ◆），之后由 RTOS 按 lz4_pr.py 格式解压到 0x4_1CA36000。

---

## 6. U-Boot/DTB 常量旁证（program 表）

`<workdir>\work\sdcardrun\boot_order_evidence.txt` §1（◆，loader1 与 compress_pr 共用此表）：

| 表项 | load | entry | start | count | 判读 |
|---|---|---|---|---|---|
| #0 | 0x40f926000 | 0x40f926000 | 0x1 | 0xd2d | **RTOS**（loader1 经 0x8201DF4 启动） |
| #2 | 0x400180000 | 0 | 0xd2e | 0x25c | **U-Boot**（CPU_ON 入口旁证 = load 地址） |
| #3 | 0x400200000 | 0 | 0xf8a | 0x2aec | 大块（疑 kernel/恢复包，○） |
| #4 | 0x401290000 | 0 | 0x3a76 | 0x34 | **DTB**（CPU_ON context 旁证 = load 地址） |
| #5 | 0x4012a0000 | 0 | 0x3aaa | 0x1ab0 | blob（○） |
| #6 | 0x4016a0000 | 0 | 0x555a | 0x92b0 | blob（○） |

注意：app 的 `0x11da39030(1,4,…)` 读的是自己的描述符 record id=4（结构见 §3.1 表），与 loader1 的 8×32B 镜像表编号**不必同义**（◇）；两者的 U-Boot/DTB 物理地址按 295/329 的既有结论应为同一组（0x4_001800000/0x4_012900000，◇）。**描述符 id=4 的 +0x40/+0x80 实际数值未经真机读数闭环（○）。**

---

## 7. ④ 最小 app 直接 CPU_ON(3) 的缺口评估

### 路线 A：不替换 RTOS，只做一个"最小任务/钩子"发 CPU_ON

寄存器级信息**已经齐了**（◆）：`mov w8,#0x84000003`（movz+movk）、`mov x1,#3`、`x2=entry`、`x4=context`、`smc #0`。缺口只剩：

1. **context 通路（○）**：monitor 从 x3 还是 x4 取 context、U-Boot 是否消费 context——不影响"能不能拉起"，影响"DTB 是哪个"。最稳妥的照抄方案是把 x3 和 x4 都设成同一 DTB 地址。
2. **入口/context 常量真机闭环（○）**：0x4_001800000/0x4_012900000 来自 loader1 表旁证，app 描述符 id=4 的实际值未读出。查法：真机在 0x11d208a38 前打断点/读栈，或 dump NAND 描述符 record id=4。
3. **门控与魔数（○→照抄即可）**：发 SMC 前不碰 0x0D154044；若从冷态开始，先清 0x4_00080C08 八字节（照抄 0x11cb68170 序列）。
4. **版本计数器（可忽略）**：那是"跳过重复加载"的缓存，最小 app 一次性加载可无视。

### 路线 B：完全替换 rtos.bin + compress_pr（从零写几百行最小系统）

除了路线 A 的 1–3，还缺：

5. **MMU 页表**：交接时 EL3 只保证 RW=1/NS=0/EL1h，页表由原 RTOS 自建（260 只给出覆盖 12GiB 与 VA↔PA 偏移，**无页表项级布局** ○）。最小 app 必须自己建恒等/偏移映射：至少 {自身代码 VA 0x1_xxxxxxxx→PA 0x4_xxxxxxxx、低窗 VA 0x0_xxxxxxxx→PA 0x4_0xxxxxxx（含 0x0D154044 若要读门控、VA 0 若照抄 sanity 读数）、0x4_00080C00/08 握手区}。或者干脆**全程 VA=PA 恒等映射**自己用 PA 发 SMC——SMC 参数本来就是 PA（x2=0x4_001800000），不依赖原 VA 窗口（◇，推荐）。
6. **栈**：eret 进来时 SP 为何值未记载（loader1 的 eret 不设 SP——SP 来自 elr 指向代码自己的初始化；原 RTOS 启动 stub 用 0x4_14660000/67000/68000/69000，260 行 269–271 ◆）。最小 app 应第一步自设 SP（任选安全 DRAM 区，避开 0x4_00080000–0x4_00081000 握手区与 0x4_0F926000 RTOS 区）。
7. **三核处置（○，最关键未知）**：loader1 把 core0/1/2 一起 eret 进 RTOS entry（boot_order_evidence 注释"eret → RTOS entry (core0/1/2)"），原 RTOS 在 3 核上跑 T-Kernel。最小替换品必须决定：让 3 个核都执行同一段"发 CPU_ON 后 wfi/自旋"的代码（最简单），还是只留一核。**不做处理的风险**：三核同时发 SMC/三核乱跑踩内存。查法：反汇编 rtos.bin 入口 0x1_0F938020 看 per-core 分支（材料 `rtos_from_program.bin` 已在 work/）。
8. **发 SMC 的异常级/安全性（◇）**：SMC 从 secure EL1 发出（原 app 在 EL1 任务里发）。monitor 分发表按 x0/x1 处理（228），未见调用者状态校验记载；从 EL1 发 `smc #0` 即可，无需切 EL3。
9. **SMC32 ID + 64 位参数（◇）**：照抄 0x84000003 + x2 全量 64 位入口（monitor 实测读 64 位，见 §2 要点）；不要换成 0xC3000003——monitor 表里只有 0x84000003（228 行 200）。
10. **warm 语义（可忽略）**：bit6 就绪标志、0x4_00080C00 唤醒路径只在 suspend 流程出现；最小 app 单次冷启动可整体跳过。
11. **后续一致性**：已打通的 1561MiB Linux 内存扩容补丁打在 U-Boot/DTB/内核侧，与 CPU_ON 无关；但最小 app 加载的 U-Boot 必须是打过补丁的那份（NAND 原表 vs SD 版本，见 329/338 的既有讨论）。

### 综合判断

写一个"几百行最小 app"在**信息上已经可行度很高**：SMC 编码、目标核、入口/context 来源、握手区、EL3 侧路径全部有指令级证据。真正阻塞的只有两点半闭环：(a) U-Boot/DTB 常量的真机数值（一次性读数即可闭环）；(b) 路线 B 下 core0/1/2 的初始行为与自建页表/栈（读 rtos.bin 入口 + 260 的页表范围即可设计）。context 的 x3/x4 通路是第三点，但按 329 既有判断（U-Boot 用内嵌 FDT）大概率不阻塞。

---

## 8. 待证项清单

| # | 待证项 | 建议查法 |
|---|---|---|
| 1 | 描述符 id=4 的 +0x40/+0x80 实际值 | 真机读栈断点（0x11d208a38 处）；或从 NAND dump 解析 record id=4 |
| 2 | monitor 0x08201D84 从 x3 还是 x4 取 context | 反汇编 `smcentry/bootmon_27_full.bin` 已有材料（analysis/comps 同目录材料在 work/），定位 0x8201D84 对 x2/x3/x4 的存储 |
| 3 | 0x0D154044 bit3 的写者与语义 | 全镜像扫 `add x?,x?,#4,lsl#12` 后 `[x?,#0x44]` 的 str/strb；结合 228 的 0x8201D84/0x8201DF4 写 0xD154244=8/6 对照 |
| 4 | rtos.bin 入口 0x1_0F938020 的 per-core 行为 | 反汇编 work/ 下 rtos_from_program.bin 入口段 |
| 5 | RTOS 侧解压后跳转链（谁调 0x1_1D5E6280、谁建 508 任务） | rtos.bin 内检索 0x1D5E6280/0xBB0280 引用 |
| 6 | VA 0 映射到 0x4_00000000 的页表证据 | RTOS 页表 dump（260 的页表材料）逐项核对低窗 |
| 7 | state 3/4/5 的语义（0x11cb67cd0/0x11cb67d30） | 继续反汇编 orchestrator 邻接函数 |

## 9. 建议的下一步

1. 读 `bootmon` 材料，闭环 x3/x4 context 通路与 CPU_ON 返回值路径（待证 2，半天）。
2. 真机/模拟器读一次描述符 id=4（待证 1，一次性）。
3. 反汇编 rtos.bin 入口，定 core0/1/2 分支与最小替换品的"三核停机位"（待证 4，路线 B 的前置）。
4. 若走路线 A：直接按 §7 路线 A 的寄存器模板写 100 行内的 SMC stub，挂进现有调试通道验证 CPU_ON(3) 返回 ALREADY_ON/成功——这是全部缺口里收益/成本比最高的一步。

## 附：本轮脚本与原始数据

- `<workdir>\OH-L2\scripts\scan_smc_hvc.py`（全镜像扫描）→ 原始窗口 dump `<workdir>\OH-L2\scripts\_smc_scan_out.txt`
- `<workdir>\OH-L2\scripts\dis_smc_wrappers.py / dis_smc_wrappers2.py / dis_smc_wrappers3.py`（包装函数/BL 反查/池读取）
- `<workdir>\OH-L2\scripts\dis_orchestrator.py`（orchestrator 全文 + 0x0D150000 池普查 + ldr #0x4044 检索）
- `<workdir>\OH-L2\scripts\dis_smc_helpers.py`、`dis_app_head.py`、`dis_app_entry.py`、`scan_final.py`

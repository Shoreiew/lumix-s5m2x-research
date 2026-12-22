# 424 · T-Kernel 服务面普查：compress_pr ↔ rtos.bin 接口量化与“全栈替换”判决

> 日期：2026-12-05｜对象：`work\compress_pr_app.bin`（36,160,000 B，VA `0x11CA36000`）、
> `work\unpacked\rtos\rtos.bin`（1,726,976 B，VA `0x10F926000`，SMP T-Kernel 1.00.01）。
> 纯静态分析（capstone 5.0.7），未连相机、未改固件、未上传。
> 产物：`work\tkernel_census\`（脚本 + CSV + 日志）。
> 证据：◆ 直证（指令/表直读）｜◇ 强推断｜○ 未验证。

---

## 〇、结论（先看 5 条）

1. **app↔RTOS 的全部控制转移都走一张 414 槽的 PLT 表**（compress_pr 文件头 `0x16C` 起，16 B/槽：
   `adrp/add/br/udf`），**0 条直连 `bl`/`b` 进入 RTOS 地址空间**。◆
   ⇒ 机械上“重定向到兼容层”非常容易：改 414 个桩即可。

2. **实际被调用的目标 396 个，调用点 57,078 个**；前 20 个目标覆盖 **88.9%** 的调用，
   长尾 180 个目标各只有 ≤2 次调用。◆

3. **语义上大头是 T-Kernel 包装层**：153 个目标引用 `tkernel_wrap.c` / `reent_core.c`
   （对象 `TSK/SEM/FLG/MBX/MTX/DTQ`）；约 33 个是 libc（`memcpy`/`memset`/`strcmp`/`printf`/
   `strftime`，集中在 rtos 偏移 `0x60000–0x9FFFF`）；20 个是 IEFW/断言类；**189 个没有字符串线索**（待分类）。◆/◇

4. **编号分发器是 IEFW 地址转换，不是相机命令**：93 槽、60 非空、**只有 17 个不同 handler**；
   app 只用了 226 次，服务号集中在 `0x2D–0x54`（`0x3E`=62 最多，25 次）。
   17 个 handler 都很小（7–187 条指令），**0 处 MMIO**。◆

5. **判决：控制面兼容层是“可做的工程”，数据面/成像引擎仍是墙。** ◆/◇
   app 面对 RTOS 的接口层**没有一处直接 MMIO**——ISP/CE/VOU/VCL 的寄存器操作、帧任务、
   中断处理都在 rtos.bin 的**驱动任务/ISR**里，不在这 396 个调用里。
   ⇒ 兼容层能让 `compress_pr` 在 LiteOS-A 上“跑起来”，但**不会自动让相机成像**；
   全栈替换的墙从“调用面未知”缩小为“数据面/驱动任务未知”，量级仍是 T2。

---

## 一、方法与环境

- 镜像与基址：`compress_pr_app.bin` → VA `0x11CA36000 + file`；`rtos.bin` → VA `0x10F926000 + off`。
- 工具：capstone 5.0.7（`<workdir>\.venv`）。
- 脚本（全部在 `work\tkernel_census\`）：

| 脚本 | 作用 | 产物 |
|---|---|---|
| `scan_calls.py` | 扫 414 槽 PLT、`bl` 调用点、直接 `bl/b` | `scan_summary.json`、`stub_sites.txt`（1.5 MB） |
| `classify_targets.py` | 396 目标首 0x300 反汇编 + 字符串/内部调用/MMIO | `targets.csv`、`data_refs.txt` |
| `name_targets.py` | 字符串线索 + 分发器服务号 | `dispatcher.json` |
| `app_context.py` | 调用点附近日志字符串 | `named_targets.csv` |
| `categorize.py` | 396 目标 + 17 handler 分类 | `cat.log` |
| `map_api_names.py` | API 名到目标的映射尝试（0 命中，见 §六） | `api_name_map.csv` |

---

## 二、接口形状（◆）

### 2.1 414 槽 PLT

- 位置：compress_pr 文件 `0x16C` 起，每槽 16 B：`adrp x16, page; add x16, x16, #imm; br x16; udf`。
- 例（`0xADC`，就是 417 用的那个）：`adrp x16,#0x10f954000; add #0x640; br x16` → `0x10F954640`（分发器）。
- 槽数 **414**；其中 **396** 有调用；其余 18 个为 0 次（可能是死代码/未用导入）。

### 2.2 调用量与长尾

```text
stub_calls        = 57,078
active targets    = 396
direct bl into RT = 0
direct b  into RT = 0
top 20 coverage   = 88.9%
calls<=2 targets  = 180
calls<=10 targets = 276
```

Top 20（按调用点降序，节选）：

| # | 调用点 | 目标 | 偏移 | 初判 |
|---:|---:|---|---|---|
| 0 | 32,365 | `0x10F94ED80` | +0x28D80 | 读全局状态/日志开关（无内部调用） |
| 1 | 5,158 | `0x10F98F780` | +0x69780 | **memcpy** |
| 2 | 4,130 | `0x10F94C7E0` | +0x267E0 | 变参 **printf 族** |
| 3 | 2,454 | `0x10F98F9C0` | +0x699C0 | **memset** |
| 4 | 1,404 | `0x10F94EDC0` | +0x28DC0 | 变参 log/printf 族 |
| 5 | 697 | `0x10F9922C0` | +0x6C2C0 | **strcmp** |
| 6 | 520 | `0x10F945650` | +0x1F650 | `tkernel_wrap.c`（对象查表） |
| 7 | 438 | `0x10F9451C0` | +0x1F1C0 | `tkernel_wrap.c` + `SEM%03d` |
| 8 | 368 | `0x10F94CB00` | +0x26B00 | 变参/日志 |
| 9 | 336 | `0x10F945890` | +0x1F890 | `tkernel_wrap.c` |
| 10 | 326 | `0x10F94CA18` | +0x26A18 | **`msr daif`**（中断屏蔽） |
| 11 | 324 | `0x10F94CAB0` | +0x26AB0 | **`mrs daif`**（恢复中断） |
| 12 | 309 | `0x10F943760` | +0x1D760 | `tkernel_wrap.c` |
| 13 | 303 | `0x10F93CBF0` | +0x16BF0 | `reent_core.c` / `UNEXPECTED_TASK_ID` |
| 14 | 296 | `0x10F949D30` | +0x23D30 | `tkernel_wrap.c` |
| 15 | 274 | `0x10F9468B0` | +0x208B0 | `tkernel_wrap.c` + IEFW addrconv |
| 16 | 273 | `0x10F93CB10` | +0x16B10 | `reent_core.c` |
| 17 | 272 | `0x10F949F90` | +0x23F90 | `tkernel_wrap.c` |
| 18 | 272 | `0x10F93CA30` | +0x16A30 | `reent_core.c` |
| 19 | 248 | `0x10F98F680` | +0x69680 | libc（LC_CTYPE 段） |

---

## 三、语义分类（◆/◇）

按目标函数体（首 0x2000）里的字符串线索：

| 类别 | 数量 | 依据 |
|---|---:|---|
| T-Kernel 包装/重入核 | **153** | `tkernel_wrap.c`、`reent_core.c`、`UNEXPECTED_TASK_ID`、`TSK/SEM/FLG/DTQ` |
| libc | **~33** | `LC_CTYPE/LC_COLLATE`、`%s%0.*d`、`%+03ld`、mem*/str*/printf |
| IEFW/断言/杂项 | 20 | `iefw:[addrconv]Sys_Addr_PVA_Initialize`、`assertion` |
| 中间件（有名字） | 1 | `MW_NF`（NAND 文件系统） |
| **无线索** | **189** | 待二阶段分类 |

分布（按目标偏移页）：

```text
+0x10000  158 targets   4,967 calls
+0x20000  102 targets  41,688 calls   ← 日志/printf/memcpy 等
+0x30000   83 targets     773 calls
+0x60000   39 targets   9,555 calls   ← libc
+0x70000    2 targets       4
+0x80000    3 targets       4
+0x90000    8 targets      81
+0xa0000    1 target        6
```

**T-Kernel 主体从 +0x10000 开始**，libc 在 +0x60000–+0x9FFFF——与 `rtos/README.md`
（T-Kernel 主体 0x010000 起、对象类名在 0x0B0A20）一致。◇

---

## 四、编号分发器：IEFW 地址转换，不是相机命令（◆）

- 入口 `0x10F954640`：`cmp w0,#0x5c` → 查 `[0x10F9546F8][w0]` → `blr`；
  另有第二钩子 `[0x10F954700]`（对象在 `0x117D29300`）。
- 表在 `0x10FABDC60`（文件 `0x197C60`）：93 项，**60 非空，17 个不同 handler**。

| handler | 首 0x2000 指令数 | 内部调用 | MMIO |
|---|---:|---:|---|
| `0x10F9520A0` / `0E0` / `0C0` / `0x100` / `0x150` / `0x1A0` | 7–15 | 0 | 0 |
| `0x10F954590` / `5B0` / `5D0` / `5F0` | 7–15 | 0 | 0 |
| `0x10F9521F0` | 186 | 8 | 0 |
| `0x10F953260` / `0x10F952AA0` / `0x10F9536A0` / `0x10F9540B0` | 151–187 | 7 | 0 |
| `0x10F952630` | 34 | 0 | 0 |

- 226 个调用点中 164 个能静态取出 `w0`，**有效服务号集中在 0x2D–0x54**：
  `0x3E(62)` 25 次、`0x48(72)` 16 次、`0x2D(45)` 15 次、`0x2E(46)` 8 次、`0x3F(63)` 8 次……
  62 个点取不到（`w0` 由变量/分支决定）。
- `0x2E` 的处理函数就是 417 里那个带 `+0x4_00000000/+0x5_00000000` 换算的分支；
  字符串 `iefw:[addrconv]Sys_Addr_PVA_Initialize` 出现在 `0x1F650/0x208B0/0x23D30` 等包装函数里。
  ⇒ 分发器是 **IEFW 的物理/虚拟地址转换 + 少量同步服务**，不是 ISP/CE 命令通道。◆

---

## 五、数据面：接口层不碰硬件（◆/◇）

1. **396 个目标，首 0x8000 字节内 0 处外设 `adrp`**；17 个 handler 同样 0 处。
   ⇒ app 面对的函数是“API/包装层”，不是寄存器级驱动。
2. **app 直连 RTOS 数据的访问只有 38 处**，全部落在同一 0x100 页
   `0x10FACB948–0x10FACB9B8`（内容是一张 8 字节指针表：`0x117D307D8/…/0x10F9E6BB4/…`）。
   这是唯一需要“原样映射”的共享数据面。◆
3. 全 rtos.bin 的“外设页” `adrp` 只有 7 处，且都是 `0x1_xxxxxxxx` 形态（secure/别名地址），
   不是 `0x0C851000`/`0x16480000`/`0x19800000` 这类裸 MMIO。
   ⇒ RTOS 内部访问硬件多半也走 IEFW 地址转换/结构体指针，而不是常量地址。◇

**推断（◇ 强）**：rtos.bin = T-Kernel + libc + IEFW + **驱动任务/ISR** + 中间件 API。
app 只调 API；真正的 ISP/CE/VOU/VCL 寄存器序列、帧任务、中断处理在**驱动任务/ISR**里，
不经过这 396 个入口。

---

## 六、判决：兼容层能“跑 app”，不能“让相机成像”

| 维度 | 结论 | 依据 |
|---|---|---|
| 机械重定向 | ✅ 容易：414 个 16 B 桩，改目标即可 | ◆ |
| 语义实现 | ⚠️ 396 个函数：153 个 T-Kernel 包装（有 T-Kernel 规范可依）+ ~33 libc + 189 个待分类 | ◆/◇ |
| 调用集中度 | ✅ 前 20 覆盖 88.9%，可先做 MVP | ◆ |
| 数据共享 | ✅ 只有 1 页 38 处指针表 | ◆ |
| 编号分发器 | ✅ 17 个 handler / ~30 个有效号，语义是 IEFW 地址转换 | ◆ |
| **成像数据面** | ❌ **不在接口里**：驱动任务/ISR 在 rtos.bin 内部；兼容层不提供它们 | ◇ 强 |
| 全栈替换量级 | **控制面：月–年级；数据面：仍是 T2（125–500 人年）** | ◇ |

**一句话**：
> 兼容层能让 `compress_pr` 在 LiteOS-A 上跑起来、能调 T-Kernel/libc/IEFW，
> 但相机不会因此能拍照——因为拍照的寄存器序列和帧任务不在 app 的调用面上。
> “全栈替换”的真正工程量仍在**把 rtos.bin 里的驱动任务/ISR 重写或重宿主**。

### 6.1 为什么“API 名映射”0 命中（限制说明）

- app 里的 `ISP_Ctrl_Output`、`CE_Peri_I2C_Open` 等 193 个 API 名**没有任何 adrp+add / 8 字节指针引用**；
  已知可引用的字符串（如 `sdk:E:IM_DISP_Set_Addr...`）都是通过**代码段内字面量池** `ldr xN,[pc,#imm]` 取的。
- 这些 API 名很可能在一张 **ID→名字表**里（供 trace/日志用），不是逐调用点引用；需要按“名字表索引”二次分析。
- 这是 `189 个无线索目标` 的主因之一，也意味着“名字→函数”不能只靠字符串 xref。

---

## 七、下一步（按价值排序）

1. **无线索 189 个目标的二阶段分类**（离线）：用调用图 + 对象操作特征
   （`msr daif`/对象表/IF 号/`tkernel_wrap` 内部调用）把 T-Kernel API 与中间件 API 分开；
   目标：把 189 降到“可解释的几类”。
2. **数据面任务清单**（离线）：从 `rtos_descriptor_tables.csv`（998 条 0x28 B 描述符，含 ISP/CE/IPCU 块名）
   与 `rtos.strings.txt`（`CE_Peri_*`、`ISP_*`、`IM_NoC_*`）建立“驱动任务 ↔ 硬件块”映射。◇
3. **MVP 兼容层原型**（模拟器/本地）：先实现 Top 20（memcpy/memset/strcmp/printf/T-Kernel 包装 +
   中断屏蔽 + 地址转换），把 414 桩重定向，验证 `compress_pr` 能否在 LiteOS-A 上过前 1000 条指令。
4. **真机路线不变**：先全片 dump（H2 通道）+ 模拟器验证；数据面结论出来前不动 program #0。

---

## 八、未验证 / 边界

1. 189 个无线索目标的确切语义（○）；本次只做了字符串/调用图特征分类。
2. 分发器 62 个动态 `w0` 的服务号（○）；需要模拟器动态跟踪。
3. 数据面驱动任务的寄存器序列（○）；本次只证明它“不在 app 接口里”。
4. 所有结论基于 V2.7 镜像；13 版固件核心参数已证冻结（`202`），但接口面未逐版比对（○）。

---

*424 完。合规：无密钥、序列号、公网 IP、口令、S9 内容。*

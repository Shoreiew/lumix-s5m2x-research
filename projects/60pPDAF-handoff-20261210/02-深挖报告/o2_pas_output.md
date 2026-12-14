# O2 · PAS 输出配置（`0x7AD010` 一次性门 / `begin_in+0xC98..` 字段）逆向与强制方案

> 子代理 `o2-pas-output`，2026-12-10 02:40–02:55（时间盒 40 min，略超），**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`，
> `file = VA − 0x1_1CA36000`，`PA = VA + 0x3_00000000`）与`work/s9unpack/compress_pr.app.bin`（S9 V2.1）；
> 未连相机、未碰 USB、未写 NAND/固件。**本报告不修改既有 analysis/HANDOVER**。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 强推断（多源自洽）**｜**○ 未闭环**。
> 工具/中间产物：`work/s9port/open/o2_dis.py`、`o2_xref.py`、`o2_xref2.py`、`o2_xref_hits.json`。

---

## 〇、一句话结论

1. **`0x7AD010` 不是"模式配置函数"**，而是**"把 ISP 配置对象 A（`0x1_16D2F290`）里的输出描述符字段搬进描述符容器 C（`0x1_15D5FEF0`）"的一次性构建函数**。它没有任何 h/SDM/帧率/模式比较（◆ 逐指令）。
2. 一次性门 `[A+0x198]` **不是模式门**，语义 = "当前配置的输出描述符已经构建过" latch：
   **fill 自己置 1（`0x7AD064`）；ISP 配置初始化函数 `0x7B32D0` 清 0（`0x7B32E0`，同函数还清 A+0x194）**。A 在 app 镜像之外（共享 DRAM），初值由启动期/另一组件置 0（◇）。
3. **fill 的写目标是 C，`begin_in`（`0x1_0F820000`）与 C 是两个不同对象**（两处独立字面量：file `0x5ECBB0`=begin_in；file `0x7AD220`=C）。ce_pas 报告里"`calc_in+0xE64` 与 `begin_in+0xC98` 是同一字段的两种外壳（差 0x1CC）"**只是 layout 关系，实例别名未证（○）**；**fill 完全不写 `begin_in+0xC98..`**（pas_writers §④ 全宽度扫描同结论）。
4. ⇒ **O2 的第一刀不应是"强制 fill"，而是运行期直接写 `begin_in+0xC98/CA4/CB0/CBC`**（ISP/CE 消费者面的字段，成本 4 B/帧、可逆、不碰 DMA 地址）。**强制 fill（F2）是第二刀**，且只有先确认"C 就是 ISP/CE 消费的实例"或"F1 写入被差分刷回"时才值得做；fill 会同时改写格式/对齐/尺寸类字段，风险高于 F1。

---

## 一、历史结论清单（TASK-PREFLIGHT §0 产出）

| 症状/地址/关键词 | 历史结论 | 依据 | 已证伪? | 与本任务异同 |
|---|---|---|---|---|
| `pas[i].output_enable` = 输出描述符 `+0xE64`（calc_in 外壳），stride `0xC`，4 路 | dump 函数 file `0x4D7584`(peak)/`0x4D75AC`(cdaf)/`0x4D75D4`(pas) 逐字段打印；`+0xC98` = begin_in 外壳，差 `0x1CC` | R138 §B2、ce_pas §2.1 | 否 | 本报告补：**两外壳的实例别名仍未证，fill 只写 calc_in 面** |
| `+0xE64` **唯一填充点** file `0x7AD010`；目标 `x19=*[0x7AD220]=0x1_15D5FEF0`，门 `[0x1_16D2F290+0x198]`，写 `+0xE60..+0xEA7`，无 h/模式判据 | 同上 | R529 §33.2、ce_pas §3.1 | 否 | 本报告给出**全函数逐指令**、门语义（置位/清零者）、写值来源 |
| S5 对 begin_in `+0xC98` 只有清零写者（W1 file `0x4AF458` / W2 file `0x689900`）；S9 有 3 个非零传播写者（`0x1DBF30/0x1DC8B0/0x60DAB0`） | "S5 缺 enable 传播" | pas_writers §②/§③/§⑦ | 否 | 本报告补：这两条清零写的是 **C 实例**+0xC98，不是 begin_in `0x1_0F820000`（◇ 对象归属见 §三-3） |
| 60p 下 PD 门 `0x388100` 调用 0 次、`pdobj+0x98`=1（需 6）、事件 G0 bit1=0 | 数据面缺口 | R529 §32 / R533 §一 | 否 | 采信 |
| 强制让视频路径跑 fill / 运行期写 `+0xC98` | **未做过**（R529 §33 只到静态定位；R533 O-2 只列思路） | R533 §三 Stage O-2 | — | 本报告给可执行改动单与判据 |
| 事后读 DRAM 判运行期字段 | 无效（退出录制即重置） | R529 §31.2、TASK-PREFLIGHT §2.3 | 已证伪 | 本报告全部要求**录制中采样** |
| `+0xE64 ↔ +0xE2C` 平移（−0x38） | 只适用共享状态对象 B=`0x1_16092920`，不适用输出描述符 | R529 §33.1、ce_pas §2.1 | 否 | 采信 |
| 改 `sdc_pdaf_enable(+0xB64)` 单独无收益 | v3.17 实测 `+0xB64=2`，实例待核 | R529 §32.3、R533 §二 O3 | 部分 | 本报告 §六 给出与 O2 的时序关系 |

---

## 二、`0x7AD010` 全函数反汇编（◆ 逐指令）

入口 **file `0x7AD010` = VA `0x1_1D1E3010` = PA `0x4_1D1E3010`**；参数 `w0`（低 8 位保存到 `w22`，最后写 `C+0xE92`）。
字面量池（函数尾部，◆ 直读）：
`file 0x7AD218 = 0x1_16D2F290`（**A = ISP 配置对象**）、
`file 0x7AD220 = 0x1_15D5FEF0`（**C = 输出描述符容器**）、
`file 0x7AD228 = 0x1_16D2F6F0`（**A+0x460 = 次级配置对象**）。

```asm
; ---- 预热：helper 填栈上 8×u16 缓冲 sp+0x3E..0x4D，helper2 返回尺度 ----
007AD010 stp  x19,x20,[sp,#-0x50]!
007AD014 stp  x22,x23,[sp,#0x18]
007AD018 and  w22,w0,#0xff          ; 保存模式/调用者参数（0 或 1）
007AD01C add  x8,sp,#0x3e           ; 输出缓冲
007AD020 str  x30,[sp,#0x28]
007AD024 bl   #0x1D1EBBD0           ; helper1: 填 sp+0x3E..0x4D（8×u16，几何/对齐候选值）
007AD028 bl   #0x1D1FD5B0           ; helper2: 返回尺度 w0（= <scale>，见下）
007AD02C mov  w23,w0
007AD030 adrp x0,#0x1D1E3000
007AD034 ldr  x20,[x0,#0x218]       ; x20 = A = 0x1_16D2F290
; ---- 一次性门 ----
007AD038 ldrb w0,[x20,#0x198]       ; 门字节
007AD03C cbz  w0,#0x1D1E3050        ; ==0 → 继续；!=0 → 直接返回（不再写）
007AD040 ldp/ldr/ldp/ret            ; 门=1 早退（不写任何字段）
; ---- 门打开：先置位，再取 C ----
007AD050 mov  w0,#1
007AD054 adrp x1,#0x1D1E3000
007AD058 ldr  x19,[x1,#0x220]       ; x19 = C = 0x1_15D5FEF0
007AD05C mov  w1,w23
007AD060 str  x21,[sp,#0x10]
007AD064 strb w0,[x20,#0x198]       ; ★ A+0x198 = 1（一次性门置位，唯一置 1 写者）
; ---- 写 C+0xE60..+0xE6B：6×u16，全来自 helper1 栈缓冲 sp+0x42/44/46/48/4A/4C ----
007AD068 ldrh w0,[sp,#0x42]; strb w0,[x19,#0xE60]; ubfx x0,x0,#8,#8; strb w0,[x19,#0xE61]
007AD078 ldrh w0,[sp,#0x44]; strb w0,[x19,#0xE62]; ...            ; +0xE62/63
007AD088 ldrh w0,[sp,#0x46]; strb w0,[x19,#0xE64]; ...            ; ★ +0xE64/65
007AD098 ldrh w0,[sp,#0x48]; strb w0,[x19,#0xE66]; ...            ; +0xE66/67
007AD0A8 ldrh w0,[sp,#0x4a]; strb w0,[x19,#0xE68]; ...            ; +0xE68/69
007AD0B8 ldrh w0,[sp,#0x4c]; strb w0,[x19,#0xE6A]; ...            ; +0xE6A/6B
007AD0C8 ldrh w0,[x20,#0x7c];  strb w0,[x19,#0xE6C]; ...          ; +0xE6C/6D ← A+0x7C
007AD0D8 adrp x0,#0x1D1E3000; ldr x0,[x0,#0x228]                  ; x0 = A+0x460
007AD0E8 ldr  x0,[x0,#0xf8]; ldrh w0,[x0,#0x60]
007AD0F0 strb w0,[x19,#0xE6E]; ...                                ; +0xE6E/6F ← [[A+0x460+0xF8]+0x60]
; ---- 计算型字段（÷1000：umull ×0x10624DD3, lsr #0x26）----
007AD0FC ldr w0,[x20,#0x1dc]; bl 0x1D1FD670; umull/lsr #0x26
007AD10C strb w0,[x19,#0xE80]; ...                                 ; +0xE80/81 = f(A+0x1DC)
007AD118 ldr w0,[x20,#0x1dc]; ldr w1,[x20,#0x1e0]; bl 0x1D1FD670; ÷1000
007AD12C strb w0,[x19,#0xE82]; ...                                 ; +0xE82/83 = f(A+0x1DC,A+0x1E0)
007AD138 ldrh w0,[x20,#0x1ec]; strb w0,[x19,#0xEA4]; ...           ; +0xEA4/EA5 ← A+0x1EC
007AD148 bl 0x1D1E67D0; strb w0,[x19,#0xEA6]; ...                  ; +0xEA6/EA7
007AD158 ldr w0,[x20,#0x1e8]; strb w0,[x19,#0xE84]; ...            ; +0xE84/85 ← A+0x1E8
007AD168 bl 0x1D1AF6D0; strb w0,[x19,#0xE86]; ...                  ; +0xE86/87
007AD178 ldr w0,[x20,#0x1e4]; strb w0,[x19,#0xE9A]; ...            ; +0xE9A/9B ← A+0x1E4
; ---- 位合成字段 ----
007AD188 ldrb w0,[x20,#0x193]; ldrb w1,[x20,#0x26]; lsl w1,w1,#8; orr w0,w1,w0,lsl #9
007AD198 ldrb w1,[x20,#0x179]; orr w0,w0,w1
007AD1A0 strb w0,[x19,#0xE8C]; ...                                 ; +0xE8C/8D = {A+0x193<<9|A+0x26<<8|A+0x179}
007AD1AC ldr w0,[x20,#0x30]; strb w0,[x19,#0xE88]; ...             ; +0xE88/89 ← A+0x30
007AD1BC ldrh w0,[x20,#0x22]; strb w0,[x19,#0xE8A]; ...            ; +0xE8A/8B ← A+0x22
007AD1CC bl 0x1D1AD350; strb w0,[x19,#0xE8E]; ...                  ; +0xE8E/8F
007AD1DC ldr w0,[x20,#0x1e0]; mov w1,w23; bl 0x1D1FD670; ÷1000
007AD1F0 strb w0,[x19,#0xE90]; ...                                 ; +0xE90/91
007AD1FC strb w22,[x19,#0xE92]      ; ★ 调用者参数 w0（0/1）
007AD200 strb wzr,[x19,#0xE93]
007AD204 ... ldp/ldr/ret 收尾
007AD214 b    #0x1D1AF7C0           ; 尾调用 helper：写 C+0xE94..0xE99（另见下）
```

**尾调用 file `0x7797C0`（VA `0x1_1D1AF7C0`）**：写 `C+0xE94/95 ← u16 [*lit 0x1D1AF810]`、`C+0xE96 ← u8 [*lit 0x1D1AF818]`、`C+0xE97=0`、`C+0xE98 ← u8 [*lit 0x1D1AF828]`、`C+0xE99=0`，然后 ret（◆）。

**入口调用者（全镜像 BL 扫描，◆）**：

| # | 调用点 file | 所在函数 | 调用参数 | 说明 |
|---|---|---|---|---|
| 1 | `0x7774A0` | `0x7773D0`（"脏标志/配置提交任务"） | `w0=1` | 命中"配置提交"分支：`mov w0,#1; bl fill` → `bl 0x1D1E6C20(1)`（post_apply）→ `strb wzr,[A+0x194]`、`str wzr,[A+0x19C]`；函数入口 `x19 = *[file 0x7774C8] = A`（◆ 直读） |
| 2 | `0x7AD23C` | `0x7AD230`（小包装） | `w0=0` | `bl fill(0)` → `strb wzr,[*[lit 0x7AD268]=A +0x194]` → 若入参非空则尾调用它。**全镜像无 BL 调用者、也无数据指针引用（◆ 扫描）** ⇒ 间接调用/未用 |

`0x7773D0` 的唯一调用者：**BL @file `0x9538F0`**（◇ 该函数体未闭合/上下文待定，○）。⇒ fill 的正常触发链是
**"某上游任务 → 0x7773D0 脏标志处理 → `bl fill(1)` → post_apply"**，不是每帧无条件执行。

---

## 三、对象身份（◆/◇ 分列）

| 对象 | VA | PA | 身份 | 依据 |
|---|---|---|---|---|
| **A**（配置对象） | `0x1_16D2F290` | `0x4_16D2F290` | ISP 配置对象，fill 的输入；簇内还有 A+0x460=`0x1_16D2F6F0`、A+0x16D0... | literals file `0x7AD218/0x7AD228/0x7AD268/0x7774C8/0x7B3310`（◆）；ISP 公共层 file `0x7B5DC0/0x7B7E18/0x7BBD78` 读 A+0xE60、`0x7B63FC` 读 A+0x7C、`0x7B3948` 读 A+0xF8（◇ 同一簇对象，按字面量直读） |
| **C**（描述符容器） | `0x1_15D5FEF0` | `0x4_15D5FEF0` | fill 的写目标；含 `output_data` 块（calc_in 外壳 `+0xDA0` 起） | literal file `0x7AD220`（◆） |
| **begin_in** | `0x1_0F820000` | `0x4_0F820000` | ISP 请求/消费对象；`stream_destination=+0xBD4`、pas=`+0xC98..` | 唯一字面量 file `0x5ECBB0`（◆）；消费链 pas_writers §③ |
| ctx / status / B 状态机 | `0x1_15C0C1E0` / `0x1_15C893D8` / `0x1_16092920` | +0x3_00000000 | 见 R529 §34 | ◆ 既有 |
| 环基址 | `0x1_0FD61E18` | `0x4_0FD61E18` | PD 帧环（0x96B8/槽） | R529 §34 |

**A 是否在 app 镜像内：不在**（`0x1_16D2F290 < 0x1_1CA36000`），是共享 DRAM 对象 ⇒ 其初值/内容由**另一组件或启动期**建立（◇，与 R355 §5.2 多核共享一致）；app 里只有读 A 和写 A 的少数点（§四）。

---

## 四、一次性门 `[A+0x198]`：读写者、初值、时序（◆/◇）

全镜像扫描（adrp+ldr 解引用 A 并跟踪后续访问，脚本 `o2_xref2.py`）：

| 角色 | 位置（file / VA） | 指令 | 语义 |
|---|---|---|---|
| **置 1** | `0x7AD064` / `0x1_1D1E3064` | `strb w0,[x20,#0x198]`（w0=1） | fill 进入后立即置位 ⇒ **同一配置只构建一次** |
| **清 0** | `0x7B32E0` / `0x1_1D1E92E0` | `strb wzr,[x19,#0x198]` | **ISP 配置初始化函数 `0x7B32D0`** 清门；同一函数紧接着 `strb wzr,[x19,#0x194]` 清"dirty"，并用与 fill **相同的 helper** 重算 A+0x1DC/0x1E0=helper2、A+0x1E4=0、A+0x1E8=helper、A+0x1EC=helper2 |
| 读（门） | `0x7AD038–0x7AD03C` | `ldrb w0,[x20,#0x198]; cbz` | fill 早退判据 |
| 读（同函数其它字段） | `0x7773E0/0x7773E8` | `ldrb w0,[x19,#0x194]`、`ldr w20,[x19,#0x19C]` | 脏标志任务读 A+0x194/+0x19C |

`0x7B32D0` 的 BL 调用者（◆）：**file `0x7BC0A0`、`0x7BC24C`、`0x7BC30C`**（都在 ISP 配置层 page `0x1D1E9000` 的 `0x7BCxxx` 段）。
⇒ **门的语义链**（◇ 强推断，多源自洽）：

```
ISP 配置更新/初始化 (0x7BCxxx)
        └─> 0x7B32D0：A+0x194=0(脏清)、A+0x198=0(门清)、重算 A+0x1DC..0x1EC
                    └─> 之后某时刻 0x7773D0 脏任务命中分支 → bl 0x7AD010(1)
                                └─> 写 C 描述符块；A+0x198=1；A+0x194=0
```

**结论（◇）**：`A+0x198` 是"**当前 A 配置已经物化到 C 描述符**"的 latch，**与 h/SDM/帧率/60p 完全无关**（◆ fill 逐指令无模式判据；◆ 清门函数也无模式判据）。A 初值 = 启动期 DRAM 0（◇，A 在镜像外，app 不能静态初始化它；未见其它写者）。
**对本任务的意义**：60p 下"描述符没被配置"**不是**门把 fill 拦掉了，而是**fill 的触发链（0x7773D0 脏任务/上游 0x9538F0）在视频配置更新时没有走到 `bl fill(1)`**（◇，静态无法再收敛到 60p 特化 —— 全镜像无 pas/模式查表，与 ce_pas §四一致）。强制 fill 时**必须处理门**：若 A+0x198 已被上一次（静照/30p）配置置 1，则直接 `bl fill` 只会秒返回、一个字段都不写（◆）。

---

## 五、字段布局：`begin_in+0xC98..` 与 `calc_in+0xE64..` 的关系（◆ 偏移 / ○ 实例别名）

### 5.1 两套外壳（◆ 两套 dump 函数逐指令交叉一致）

| 子结构字段 | 相对子结构 | **calc_in 外壳**（`output_data=calc_in+0xDA0`） | **begin_in 外壳**（`stream_destination=begin_in+0xBD4`） |
|---|---|---|---|
| peak.output_enable | `+0xC2` | `+0xE62` | `+0xC96` |
| cdaf.output_enable | `+0xC3` | `+0xE63` | `+0xC97` |
| **pas[i].output_enable** | **`+0xC4 + i*0xC`** | **`+0xE64 / E70 / E7C / E88`** | **`+0xC98 / CA4 / CB0 / CBC`** |
| dfd_zm.output_enable | `+0xF4` | `+0xE94` | `+0xCC8` |
| dfd_me_zm.output_enable | `+0xFC` | `+0xE9C` | `+0xCD0` |
| trk_me_zm / trk_color_zm | `+0x104` / `+0x10C` | `+0xEA4` / `+0xEAC` | `+0xCD8` / `+0xCE0` |
| moe.output_enable | `+0x10D` | `+0xEAD` | — |

两外壳的固定差 = `0x1CC`（`0xDA0−0xBD4`，也等于 `0xE64−0xC98`）◆。
**若 `begin_in` 是 `calc_in` 的内嵌成员且位于 `calc_in+0x1CC`，则两者是同一块 DRAM 的别名** ⇒ `+0xE64` 与 `+0xC98` 同字节。**该前提未证（○）**：本报告找到的字面量把 begin_in（`0x1_0F820000`）与 C（`0x1_15D5FEF0`）指为**两个不同对象**；且 **fill 的 store 表里没有任何 `+0xC98..+0xCBF` 地址**（◆，写点全在 `+0xE60..+0xEA7`）——若别名成立，fill 写 `+0xE64` 时指令上的 imm 会是 `0xE64` 而不是 `0xC98`，两者并不矛盾，但**无法从静态指令区分**，只能运行期读 `ctx+0x318` 指针或写一侧看另一侧是否跟着变。

### 5.2 fill 实际写值（◆ 指令直读；语义 ◇）

| C 偏移（calc_in 外壳） | 子结构偏移 | 写入值来源 | 字段候选（◇） |
|---|---|---|---|
| `+0xE60/61, E62/63, E64/65, E66/67, E68/69, E6A/6B` | `+0xC0..+0xCB` | helper `0x1D1EBBD0` 填的栈 u16（sp+0x42/44/46/48/4A/4C） | 输出使能/pipe_ch/write_data_path/alignment_strip_byte/alignment_lineoffset_byte 族（138 §B2 的 raw/yc 字段序）；**注意 `+0xC2/63`=peak/cdaf 使能对、`+0xC4..`=pas[0] 槽** |
| `+0xE6C/6D, E6E/6F` | `+0xCC/+0xCE` | `A+0x7C`(u16)；`[[A+0x460+0xF8]+0x60]`(u16) | pas[0] 槽后 8B（尺寸/地址候选） |
| `+0xE80/81, E82/83` | `+0xE0/+0xE2` | f(A+0x1DC)、f(A+0x1DC,A+0x1E0)，÷1000 | yc/map 尺寸类 |
| `+0xE84/85, E86/87` | `+0xE4/+0xE6` | A+0x1E8；helper `0x1D1AF6D0` | 同上 |
| `+0xE88/89, E8A/8B, E8C/8D, E8E/8F` | `+0xE8..+0xEF`（**pas[3] 槽**） | A+0x30；A+0x22(u16)；`{A+0x193<<9\|A+0x26<<8\|A+0x179}`；helper `0x1D1AD350` | pas[3] 各字段 |
| `+0xE90/91, E92, E93` | `+0xF0..+0xF3`（pas[3] 槽尾） | f(A+0x1E0,w23)÷1000；**调用者参数 w0**；0 | pas[3] 尾 + 模式字节 |
| `+0xEA4/EA5, EA6/EA7` | `+0x104/+0x106` | A+0x1EC；helper `0x1D1E67D0` | trk_me_zm 族 |
| 尾调 `+0xE94..0xE99` | `+0xF4..+0xF9` | 3 个全局字面量 u16/u8 | dfd_zm 族 |

> **关键诚实保留（○）**：`+0xE64` 到底是不是"使能位"取决于 dump 函数对 C 的解释。fill 写入的是 **6×u16（几何/格式值）+ 计算值**，若 C 就是 `calc_in`（dump 面成立），则 **`+0xE64` 的低字节 = 一个 u16 几何值的低字节**，未必是 1——即"**强制 fill 未必把 pas 使能写成 1**"。这是 O2 不能只靠 fill 的决定性原因，必须运行期判读（§八）。
> 另一个可能（◇）：fill 写的是 CE 输入描述符 `write_pas_in`（字段名 `request_id/process_id/picture_id/alignment_*/sampling_type/*_enable/pas_info[].format/address_lsi/lineoffset_byte/size_pix.width/height`，串 file `0x1D1FE38–0x1D20199`◆，与 `+0xE60..` 偏移序列吻合度高），若如此则 `+0xE64` 属于 **DMA 描述符（format）**，**不是** `output_enable`。**两种解释都保留，判据见 §八 Step 0。**

### 5.3 运行期地址（PA；◆ 偏移 × ◇ 实例）

| 对象 | 字段 | VA | **PA** |
|---|---|---|---|
| begin_in | peak / cdaf enable | `0x1_0F820C96` / `0x1_0F820C97` | **`0x4_0F820C96` / `0x4_0F820C97`** |
| begin_in | **pas[0..3].output_enable** | `0x1_0F820C98/CA4/CB0/CBC` | **`0x4_0F820C98 / 0x4_0F820CA4 / 0x4_0F820CB0 / 0x4_0F820CBC`** |
| begin_in | sdc_pdaf_enable | `0x1_0F820B64` | **`0x4_0F820B64`** |
| C（calc_in 面） | **pas[0..3]** | `0x1_15D60D54/D60/D6C/D78` | **`0x4_15D60D54 / 0x4_15D60D60 / 0x4_15D60D6C / 0x4_15D60D78`** |
| C | begin_in 外壳 +0xC98（W1/W2 清零目标） | `0x1_15D60B88` | `0x4_15D60B88` |
| C | peak/cdaf（+0xE62/63） | `0x1_15D60D52/53` | `0x4_15D60D52/53` |
| A | **一次性门 +0x198** | `0x1_16D2F428` | **`0x4_16D2F428`** |
| A | dirty +0x194 / +0x19C | `0x1_16D2F424` / `0x1_16D2F42C` | `0x4_16D2F424` / `0x4_16D2F42C` |
| ctx | 活跃 begin_in 指针（ctx+0x318） | `0x1_15C0C4F8` | **`0x4_15C0C4F8`**（解实例用） |
| status(pdobj) | PD 数据面 +0x98（需==6） | `0x1_15C89470` | **`0x4_15C89470`** |
| 事件块 | G0 bit1（J1） | `0x1_160B6658` | `0x4_160B6658` |
| B 状态机 | +0xE2C | `0x1_1609374C` | `0x4_1609374C` |

**建议值（对照 S9 正常值）**：S9 的 3 个非零传播写者是 `strb w0,[x1,#0xC98]`，`w0 = [ctx+0x4A22]`（运行期 0/1 标志）；S9 setter `0x65D180` 也是 `w0>0→1、≤0→0` 写同一字段（pas_writers §②/§④）。
⇒ **S5 正常值形态 = u8 `0x01`（bool），每 pas 项 1 字节、stride 0xC，写 `+0xC98/CA4/CB0/CBC` 四个字节**。若只想开一路，先只写 pas[0]=`0x01`（单变量）。

---

## 六、与 `sdc_pdaf_enable(A? begin_in+0xB64)` 的先后/覆盖关系（◆/◇）

- **fill（`0x7AD010`）不读也不写 `+0xB64`**（◆ 逐指令；写点仅 C+0xE60..0xEA7 与 A+0x198）。两字段**无直接覆盖关系**。
- `+0xB64` 的 setter 是 `0x5CC650`（per-mode 事件 `0x5E` 驱动，条件写 `+0xB64` 与镜像 B+`0x6998`；R355 §⑥/R529 §32.3）；v3.17 录制中实测 `+0xB64=2`（bool 语义外第三值 ⇒ 实例/来源存疑，R529 §32.3 ○）。
- **ISP 侧消费者 `Isp_common_StatPas`（file `0xCEEE80`，串 `"enable_pas_2nd_out: true, senStripNum: %d"`）同时读 `begin_in+0xC98` 与 `+0xB64`**（pas_writers §③A、138 §B3）⇒ 两者是**并联输入**，都满足才产 PAS 统计（◇）。
- **覆盖风险（更重要）**：
  1. 清零写者 **W2 = file `0x689900`（kaosvc 流链）**：在**流复位/启停**时把 C+0xC80..0xCA7 清零 ⇒ 若我们的写入发生在"流启动前"，会被清掉；**每帧写（流启动后）才稳**。
  2. 配置差分 `0xD1C4C0` 在 `0xD1E9E4` 比较 `x19+0xC98` vs `[x21+0x740]+0xC98`（只比较/打印，pas 无 store，◆ pas_writers §③C）⇒ **若存在从 shadow 回写 live 的 apply 分支（未定位 ○），每帧写在 diff 之后才有效**。
- **时序建议**：先 `+0xB64`（O3）后 `+0xC98`（O2）分开两次真机验证；两者不要同包首验（单变量原则）。

---

## 七、"强制让 fill 对视频路径跑一次"：会写什么、副作用、最小强制位置

### 7.1 会写什么（◆ 全函数 + 尾调）

| 写目标 | 数量 | 内容 |
|---|---|---|
| C+0xE60..0xEA7 | 26 个半字写（含 `+0xE64/65`） | §5.2 表；含**格式/对齐/尺寸/使能位混合**（语义 ◇） |
| C+0xE94..0xE99（尾调） | 5 写 | dfd_zm/dfd_me_zm 族 |
| A+0x198 | 1 | 门置 1（副作用：**本配置的"已构建"latch 被消耗**；若 A 配置本身是错的（60p 无配置），等于把错误描述符标记为"已构建"，后续真实配置更新必须靠 `0x7B32D0` 清门才能重建 — 该函数走配置更新链，正常可清） |
| 其它 | 0 | **不碰** A+0xB64、begin_in、ctx/status/事件块/环、B 状态机 |

### 7.2 是否"只影响 PAS 输出"

**否**（◆）。fill 一次改写**整个输出描述符块**（`+0xC0..+0xF9` 区段的格式/对齐/尺寸 + 多路使能位），不只是 pas 使能；同时它按 A 配置重算的字段里若含 **DMA 地址/尺寸**（write_pas_in 解释，◇），而 A 里 60p 配置是空的/陈旧的，**可能把无效 DMA 描述符装进 CE** ⇒ 风险高于"只写 4 个使能字节"。
**⇒ 判定：F2（强制 fill）不能作为 O2 的第一刀**；先做 F1（只写 4 个使能字节）。

### 7.3 最小强制位置（按推荐顺序）

| 方案 | 做法 | 最小改动 | 适用前提 |
|---|---|---|---|
| **F1（推荐，先做）** | **不触发 fill**；cave 每帧直接写 `begin_in+0xC98/CA4/CB0/CBC = 1` | hook file `0x33C444`（录像热站点，R529 验证过）或 `0x3893C0`（R529 §34.2 推荐）→ cave（<120 B） | 无（纯运行期写，可逆） |
| F2a | cave：`mov w0,#1; bl 0x1_1D1E3010`（fill 无必须参数，全局读 A/A+0x460/C）；若 A+0x198 已=1 先 `strb wzr,[A+0x198]` 再调用 | 上述 hook + cave 约 40 B | **先确认 A 的 60p 配置有效**（A+0x194/+0x19C 由配置链写入且 [A+0x1DC..] 非 0） |
| F2b（静态改门，不推荐） | file `0x7AD038–0x7AD03C`：`ldrb w0,[x20,#0x198]; cbz w0,+0x14` 改为 `ldrb`+`nop`（或整对改 `mov w0,#0`）→ 每次调用都写 | 4 B text patch | **无效**：fill 在视频路径上根本没有调用者（◆ 只有 2 个 BL），改门不增加调用 |
| F3 | 把 `0x7B32D0`（清门函数）从视频配置链里强制调用 | 8 B 调用插入 | 需先证视频配置链经过 `0x7BCxxx` 三调用者之一（○） |

> **F2 的最少指令**（若走 cave）：`mov w0,#1; bl fill;` 8 B（fill 自带门/全局；调用后 `A+0x198=1` ⇒ **每次开机最多生效一次**；要每帧/每次配置都重建，必须先清 A+0x198 ⇒ +4 B `strb wzr,[A+0x198]`）。

---

## 八、O2 真机验证方案（单变量、录制中采样、可回滚）

> 前置红线：只 DRAM 写（cave/运行期），**不写 NAND/固件**；相机断电即恢复。真机操作仍按 `HANDOVER/机身状态-20261209.md` 与 `USB调试控制台-安全使用与红线-20261209.md`。
> 历史 cave 可用区：`file 0x1DC0..0x1FFF`（576 B，原始零，TASK-PREFLIGHT §2 唯一推荐区）；hook 站点用未 patch 过的行。

### Step 0（只读探针，必做｜解决 4 个 ○）

cave 每帧采样并写"洞"（seq + 值），录制中采样、退出后读洞：

| # | 语义 | PA | 宽 | 判读 |
|---|---|---|---|---|
| S1 | begin_in 面 pas[0..3] | `0x4_0F820C98/CA4/CB0/CBC` | u8×4 | 60p 基线应为 0 |
| S2 | peak/cdaf 对照 | `0x4_0F820C96/C97` | u8×2 | 若 peak=1 而 pas=0 ⇒ 选择性未开 |
| S3 | sdc_pdaf_enable | `0x4_0F820B64` | u8 | v3.17 曾读 2（实例存疑） |
| S4 | C 面 pas[0..3] | `0x4_15D60D54/D60/D6C/D78` | u8×4 | **与 S1 对照 ⇒ 判别名（同变=别名；不动=两个对象）** |
| S5 | 活跃 begin_in 指针 | `0x4_15C0C4F8` | u64 | 与 `0x1_0F820000`/`0x1_15D5FEF0` 比对 |
| S6 | `[[ctx+0x318]+0xC98]`（cave 内 2 条 ldr） | 间接 | u8 | ISP 真正消费面 |
| S7 | pdobj+0x98 | `0x4_15C89470` | u8 | 需 ==6 |
| S8 | 事件 G0 bit1 | `0x4_160B6658` | u32 | 0=未武装 |
| S9 | PD 帧环 slot[+0]/[+4] | `0x4_0FD61E18+(n&0xF)*0x96B8` | u8/u32 | 环空=无 PD 数据 |
| S10 | fill 门 / dirty | `0x4_16D2F428` / `0x4_16D2F424` | u8 | **门值 = fill 是否已跑过的直接证据** |
| S11 | 0x388100 调用计数（放洞） | — | u32 | 基线 0 |

**Step 0 判据**：
- S5 指向 `0x1_0F820000` ⇒ ISP 消费的就是 begin_in 面 ⇒ F1 直接写它；
- S5 指向 `0x1_15D5FEF0`（=C）⇒ 应改写 **C+0xE64..**（或说明别名成立，S1 与 S4 同步变）；
- S1/S4 同时非 0 或 S5 指第三个实例 ⇒ 先锚定实例再动手（历史最大陷阱 R355 §⑦-1）。

### Step 1（F1：只写 4 个使能字节）

cave（每帧、在录像热站点 `file 0x33C444` 或 `0x3893C0`）：
```
; 单变量：只写 begin_in 面 pas[0..3] = 1
adrp x8, 0x1_0F820000        ; 0xB0000000 | page
mov  w9, #1
strb w9, [x8, #0xC98]
strb w9, [x8, #0xCA4]
strb w9, [x8, #0xCB0]
strb w9, [x8, #0xCBC]
dc   civac, x8               ; ★ 关键：4 行里写，CE 走 DMA 读 → 必须 clean（见风险 R2）
dsb  ish
; 洞：seq++；再读 S1/S4/S6/S7/S8 下帧可见
```
**判据矩阵**（录制中；能区分"没触发/触发了没生效/生效了被清掉"）：

| 观测 | 判定 | 下一步 |
|---|---|---|
| 洞 seq 不增 | cave 未执行（hook 站点点错/取指残留） | 换站点/恢复后重打（TASK-PREFLIGHT §2.2） |
| S1 采样仍全 0（写完同帧读回=1，下帧读回=0） | **被清掉**：W2 流复位/差分 apply 覆盖 | 把写入移到 W2 之后（hook 更晚的每帧点），或同时写 shadow（待定位） |
| S1 稳定=1，S7 仍=1 / S8=0 / S9 环空 | **写入成功但 CE 仍未产数据** | 加 O3（`+0xB64=1`）→ 再走 O1 事件；查 CE `pd_pixel` |
| S1=1、S4 跟着=1 | 别名成立（C 与 begin_in 同一块） | 后续只需维护一侧 |
| S1=1、S4 不动、S6=0 | 写的是"未被消费的实例" ⇒ 实例错 | 用 S5 指针重定向写入地址 |
| S1=1、S7→6 / S8 bit1=1 / S9 有有效 slot | **PAS 输出与 PD 数据面打通** | 验证 0x388100 计数、AF 行为；转 O4 |
| CE 报错/黑屏/复位 | 使能了无缓冲的输出（见 R1） | 立即停写、拔电池、回滚 cave |

### Step 2（仅在 Step 1 失败且 S5 指 C 时）：F2 强制 fill

- cave：`strb wzr,[A+0x198]; mov w0,#1; bl 0x1_1D1E3010`（8–12 B），其余同 Step 1；
- 判据：**S10 门=1（fill 真跑了）**、S4 由 0→非 0、S1/S6 是否跟着变；
- 若 S4 仍未变 ⇒ fill 对 C 的写被门拦住/写偏移不是你想的字段 ⇒ 放弃 F2，回 Step 1。

### 风险与回滚

| # | 风险 | 说明/缓解 |
|---|---|---|
| R1 | 使能了无有效 buffer 的 PAS 输出 ⇒ CE/ISP 读无效 DMA 地址 | F1 只写使能位、不写地址 ⇒ 若 CE 仍用旧（无效）地址会报错但通常可恢复；**F2 会重写格式/尺寸/地址类字段 ⇒ 风险最高，只放在 Step 2**。出现黑屏/复位 ⇒ 停写 |
| R2 | **cache 一致性**：app 写（cacheable）→ CE DMA 读 | 历史 cave 若只 `str` 不 clean，CE 可能读到旧 0（写成功但"没生效"的假象）。**每帧写后 `dc civac` + `dsb ish`**；判据里必须用"同帧读回 vs 下帧 CE 侧表现"区分 |
| R3 | 写错实例（A/B/C/P 多实例） | Step 0 的 S5/S6 先锚定；不锚定不动手 |
| R4 | 与 O1/O3 叠加变量 | 一次一变量：O2 单独、O3 单独；不同包 |
| 回滚 | 撤 cave hook（写回原 4 B）+ 拔电池 | 全部 DRAM-only，NAND 零改动；cave 区原始零，恢复=写回 hook 原字节 |

---

## 九、证据等级

| 结论 | 等级 | 依据 |
|---|---|---|
| `0x7AD010` 全函数逐指令（入口/参数/写点/字面量/尾调） | **◆** | capstone 直读（本报告 §二） |
| 门 `A+0x198`：置 1=fill 自己 `0x7AD064`；清 0=`0x7B32D0`(`0x7B32E0`)；读=fill `0x7AD038` | **◆** | 全镜像 adrp+ldr 解引用 A 跟踪（`o2_xref2.py`）；A 字面量 file `0x7AD218/0x7AD268/0x7774C8/0x7B3310` 直读 |
| fill 调用者只有 2 个（file `0x7774A0` w0=1；file `0x7AD23C` w0=0），后者无 BL/无数据指针 | **◆** | 全镜像 BL 扫描 + 数据 qword 扫描 |
| fill 不写 `begin_in+0xC98..`、不写 `+0xB64` | **◆** | 全 store 表直读（写点全在 C+0xE60..0xEA7） |
| `begin_in(0x1_0F820000)` 与 `C(0x1_15D5FEF0)` 是两个对象；0x1CC 别名 | **◆ / ○** | 字面量直读 ◆；实例别名未证 ○ |
| 门语义 = "描述符已构建" latch，非模式判据；A 初值 0 来自启动期 | **◇** | 多源自洽（无模式判据 ◆；A 在镜像外 ⇒ 静态初值不可见 ◆；未见第三写者 ○） |
| fill 写 `+0xE64` 是"使能位"还是"DMA 描述符字段" | **○** | 两种 dump 命名（output_data.pas.output_enable vs write_pas_in.pas_info.format）都指向同一偏移区；须运行期判（§八 Step 0 S4/S5） |
| h1v3 下 60p 没有走 fill 触发链（0x7773D0/0x9538F0） | **◇** | 静态无模式判据；触发链存在且非每帧；60p 断点侧证 R533 §一 |
| S9 正常值 = u8 `1`（pas 4 字节） | **◆** | S9 传播写者 `strb w0,[x1,#0xC98]`，w0=[ctx+0x4A22]；setter `0x65D180` 0/1（pas_writers §②） |
| F1（运行期写 4 字节）可行、F2（强制 fill）有 DMA 字段风险 | **◇** | 字段布局 ◆ + 消费链 pas_writers §③ + 写值形态 ◆；真机未验 |

---

## 十、未闭环（按优先级，给下一轮）

1. **实例别名**：`ctx+0x318` 运行期指向哪个对象（begin_in `0x1_0F820000` / C `0x1_15D5FEF0` / 第三实例）——Step 0 S5/S6 直接给答案。
2. **fill 触发链的 60p 缺口**：`0x7773D0` 的唯一调用者 `0x9538F0` 所在函数未闭合（○）；需要它 → 判断 60p 配置更新是否根本不进 `0x7773D0`。
3. **`+0xE64` 语义**：C 面 `+0xE60..` 区段被哪个 dump 函数消费（`[CalcOutputDataSize (Input)]`/`[WritePasData (Input)]` 的调用者与实参未定位 ○）。
4. **shadow 回写**：`0xD1C4C0` 差分之后是否存在 apply 回写 `+0xC98`（W2 之外）；若有，F1 写入点必须在其后。
5. **A 的写入者**：A+0x1DC/0x1E0/0x1E4/0x1E8/0x1EC 在 `0x7B32D0` 里被初始化，但 60p 下该函数是否执行（`0x7BCxxx` 三调用点的模式判据）○。
6. **`+0xB64=2` 的实例/语义**（R529 §32.3 遗留）。

---

## 附：本任务产出文件

```
work/s9port/open/o2_pas_output.md   ← 本报告
work/s9port/open/o2_dis.py          ← 0x7AD010 反汇编 + 字面量池读取
work/s9port/open/o2_xref.py         ← adrp+ldr 字面量 xref 扫描（初版，含 bug 记录）
work/s9port/open/o2_xref2.py        ← A/C 对象访问者 + +0x194/0x198 存取跟踪
work/s9port/open/o2_xref_hits.json  ← 1683 条对象加载点（A/C/A+0x460/begin_in）
```

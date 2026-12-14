# deep-ce-isp · CE/ISP 侧 PAS/PD 配置链全解（Isp_common_StatPas → CE_STAT_PAS → PD 数据）

> 子代理 `deep-ce-isp`，2026-12-10 08:4x–09:4x（时间盒 60 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B）、`work/rtos_from_program.bin`、
> 以及 `work/s9port/` 既有产物与 `analysis/` 历史报告；**未连相机/USB、未写任何字节、未调用
> `lumix_test_gate`（无上机操作，不适用）**。
> 换算：**file = VA − `0x1_1CA36000`；PA = VA + `0x3_00000000`**（VA 为 36-bit 段地址，
> 本机 capstone 输出按低 32 位显示，本文一律给 file 偏移）。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 强推断（多源自洽）**｜**○ 未闭环**。
> 反汇编：capstone 5.0.7（`.venv-mac`）；全部中间 dump 在 `work/s9port/open/deep_art/`
> （`statpas_full.txt` = 0xCEEE80 起 0x4DA0 B 全量反汇编；`ce_*.txt` = CE 访问器；`xref2.py` = 全镜像 BL/B 交叉引用）。

---

## 〇、一句话结论

**`Isp_common_StatPas`（entry file `0xCEEE80`，函数体 `0xCEEE80–0xCF3C1F`，0x4DA0 B ≈4968 条）不是"配置 PD 的函数"，而是一个每"ISP 统计请求"执行的巨型分发/求和函数；它只在 4 个 PAS 输出使能（`begin_in+0xC98/CA4/CB0/CBC`）全部非 0 时才往下走，否则入口 `cbz` 直接返回 0（CE 一个寄存器都不碰）。**
往下走之后，它按 **sensor strip 数 = `[ctx+0x368]+0xC`** 循环，逐路调用 CE STAT PAS 访问器
`AD1ED0`（每路 PAS 区域/Start_Write）、`AD2660`，再在特定模式下调用
`AD09C0`（CE STAT PAS 块使能）、`AD0BE0`、**`AD0D30`（= `CE_STAT_PAS_TOP_Ctrl`：pd_pixel/mode/pgain_mode 在这里下装）**、
`AD2A10`、`AD1A60`。这些函数都是 **app 侧的 CE 驱动薄封装**：直接读写 **CE 寄存器窗口 PA `0x0D150000`**
（◆ 字面量；如 `+0x20B4`），并调用 file `0x8FD10/0x8FE00/0x8FEA0/0x8FF60` 的 CE 驱动 API。
**`pd_pixel` 不是 per-mode 常量**：它就是 `pastop_ctrl[+0x00]`，在这唯一到达的路径里**硬编码 = 1**（◆ 双重证据：调用者 `str w0,[sp,#0x20C]` 且 `w0=1`；`CE_STAT_PAS_TOP_Ctrl` 错误串 `pastop_ctrl->pd_pixel = %d` 读的是 `[x19+0]`）。同一块还硬编码 `mode=1`、`int_mode=2`，`pgain_mode = !byte[[ctx+0x368]+0x118]`；**PAS DMA 描述符 `pas_info[].address_lsi` 在 app 的 CE 访问器里没有写者（○）**，PD 数据本身是 **CE 硬件 DMA 写 DRAM**（app/RTOS 均无写者：o4 编码级负证明 + RTOS 无 PAS 字符串 ◆），因此 `ctx+0xAEAC` 的生产者 = **CE/PAS DMA 引擎**，其目标地址必须由某个 `write_pas_in` 请求结构的 `address_lsi` 给出——该结构的**填充者在 app 内尚未定位**，是唯一还缺的"写者"环。

**30p vs 60p 差异（◇，最强候选）**：链路本身没有 h/SDM/帧率判据；差异全部来自上游输入：
① `begin_in` 的 4 路 `output_enable` 是否被填非 0（唯一填充点 `0x7AD010`，无模式判据，是否在 60p 视频请求路径上跑是 ○）；
② `senStripNum = [ctx+0x368]+0xC`：h1v3 把 SDM10 改成 **h=1 / v=3**，strip/输出路数从 30p 的 1 路变成 3 路，这条**循环/面积配置链在 v=3 下没被验证过**；
③ CE TOP ctrl 的 `pd_pixel` 只取决于全局对象 `[0x1_178B95DC]`，h1v3 没有动它。
⇒ 语义正确修法 = **让 60p 的 `begin_in` 配置（尤其 4 个 output_enable + strip 数/面积）由正常视频请求链写入**，而不是盲写 CE `pd_pixel`；判据必须"录制中采样"上述字段 + CE 寄存器 + PD 环。

---

## 一、历史结论清单（六门①，先查后做）

扫描命令：`grep -rn` 于 `analysis/*.md`、`HANDOVER/*.md`、`work/s9port/**`、`work/mode7/**`，
关键词 = 症状（60p 无 PDAF/PD 环空/pdobj+0x98=1）、地址（`0xCEEE80`、`0xAD0D90`、`0xAD09C0`、
`0x7AD010`、`ctx+0xAEAC`、`ctx+0x318`、`0xB64`、`0xC98`）、函数名（`Isp_common_StatPas`、`SetPasSpt`、
`CalcPasInOverlapAndOutArea`、`StatPasCb`）。

| 症状/地址 | 历史结论 | 已证伪? | 与本例异同 |
|---|---|---|---|
| `Isp_common_StatPas` file `0xCEEE80`（VA `0x1_1D724E80`） | 只在 138 §B3 被列为"PAS 设置/状态机（0xCF04xx–0xCF16xx）"；模拟器 lens 线 3240/5s（R529 §38、`sim_rec_pd.md`） | 否 | **本任务首次给全函数体/调用者/内部 CE 调用图**；并更正 138 的入口/范围口径（0xCEEE80 起 0x4DA0 B，0xCF04xx 是函数内 CE 配置块） |
| `CE_STAT_PAS_TOP_Ctrl.pd_pixel` file `0xAD0D90–0xAD0FBC` | 138 §B4：`pd_pixel` 由"上游读出模式给出"，为 0 则 PAS 无输入；o4 §4.1 补"由 `Isp_common_StatPas` 调用（`CF04D0→0xAD09C0` 等）" | 未证伪 | **更正**：`0xAD0D90` 不是 dump/打印，也**没有被任何 BL 直接调用**——`0xAD0D30` 是入口，`b.ls 0xAD0D90` 跳到同一函数的延续体；它是 CE 命令下装器（参数结构由 `Isp_common_StatPas` 在 `0xCF0500–0xCF056C` 拼） |
| `pas[i].output_enable` = `begin_in+0xC98+i*0xC` | `ce_pas.md`：`+0xC98` 是 begin_in 视角，`calc_in+0xE64` 是 calc 视角（差 0x1CC）；S5 app 对 `+0xC98` 只有清零写者 | 否 | 本任务确认 `Isp_common_StatPas` **入口第一门 = `+0xC98/CA4/CB0/CBC` 全非 0 才继续**（◆），使"输出使能缺失"与"CE 完全不配置"直接因果挂钩 |
| 唯一填充点 `0x7AD010` 写 `output_data`（`+0xE60..`） | o2 §二：全函数；源 = `[0x1_1D1E3218]` 配置对象 + helper；一次性门 `[A+0x198]`；无 h/帧率判据 | 否 | 本任务补：它逐 u16 写 `calc_in+0xE60..0xE6F`（=begin_in+0xC94..+0xCA3，含 pas[0]/pas[1] 区）等 0xE60–0xEF4 全段；是否在 60p 视频请求路径执行 = ○（模拟器 REC 下 builder 站点 `0x847F38` 0 次，R529） |
| `ctx+0xAEAC` 写者 | 351/443：快照 `0x37DC50` 从 `ctx+0xAEAC` 拷 0x30D8；o4 §3.3：**app 内编码级负证明无写者** | 否（本轮复核一致） | 本任务补 RTOS 负证据：`rtos_from_program.bin` 无 `sdc_pdaf_enable/pas_info/pd_pixel/StatPas` 字符串（◆），只有 `ISPDAF` ⇒ 生产者在 **CE 硬件 DMA**，跨组件面 = CE 驱动/请求结构 |
| `begin_in+0xB64 sdc_pdaf_enable` | 138 §B1：C1/C2 门；o2/o4 曾写"Isp_common_StatPas 同时读 +0xC98 与 +0xB64" | **本任务更正**：`0xCEEE80` 全函数 0x4DA0 B 内 **没有一处读 `#0xB64`**（grep `b64` 仅命中 `0xCF0B64` 等指令地址）⇒ `+0xB64` 不是该函数的输入，读它在 PAS 状态机 `0x633D40`/builder 侧 | 同题不同层，需在文档中去掉"StatPas 读 +0xB64"的说法 |
| 60p 根因 H1 = `B+0x6245==3` 事件门 / PD 环空 | R529 §31–§38、pas_event.md：事件位 J1 唯一置位点 `0x677F94`；60p 下 PD 门 `0x388100` 0 次 | 部分证伪（网格/状态机已证伪） | 本任务给"数据面"上游的确定性因果：**4 个 output_enable=0 ⇒ CE 配置块根本不执行**，可解释"环空/无数据"而无需事件门异常 |
| 事后读 DRAM 判运行期字段 | 已证伪（R529 §31.2、TASK-PREFLIGHT §2.3） | ◆ 证伪 | 本任务所有验证判据均要求"录制中采样（cave/hook）" |
| `Isp_common_StatPas` 的 `+0xB64`/`+0xC98` 读者 | `pas_writers.md` §③A 笼统称"同时读" | 部分 | 本任务逐条指令核实：只读 `+0xC98/CA4/CB0/CBC`、`ctx+0x368/+0x3E8/+0x468/+0x900/+0x318/+0x9DD/+0xB` |

---

## 二、`Isp_common_StatPas` 全函数（回答任务 1）

### 2.1 形态与边界（◆）

| 项 | 值 |
|---|---|
| entry | file `0xCEEE80`（VA `0x1_1D724E80`，PA `0x4_1D724E80`） |
| 函数体 | `0xCEEE80–0xCF3C1F`（**0x4DA0 B**）；下一函数 prologue = `0xCF3C20`（`sub sp,sp,#0x110`）；prologue 扫描见 `deep_art/scan2.py` |
| prologue | `sub sp, sp, #0x600`；保存 x19–x25/x30；栈上初始化多块命令/中间结构（0x19C..0x5FF 大量 `stp xzr`） |
| 入参 | `x0 = ctx`（运行期模拟器实测 `0x1_17CDA6F8`，R529 §38.2 / `sim_rec_pd.md` §286；多实例轮换，不是 begin_in 本身） |
| 返回 | `w0` = 状态码（0=成功/跳过；2/3/…=错误或 TOUT；调用者把返回值存 `[slot+0x4B4]`） |
| 名字证据 | 函数内 6 处日志字符串引用 `0x1_1EBC9F58` = `"Isp_common_StatPas"`（literal @file `0xCF20B8`，xref @file `0xCF05E4/CF0FB8/CF1010/CF1228/CF1434/CF1460` ◆）；同函数另用 `"enable_pas_2nd_out: true, senStripNum: %d"`（0x1_1EBC9DF0）、`"PAS setting_enable %d"`（0x1_1EBC9E7F 邻区） |
| 形态 | **不是定时器**：镜像内无该地址的回调注册字面量（沿用 pas_recon 的 8B 常量扫描方法）；被**同步 BL** 调用（见 2.5） |

### 2.2 输入对象表（◆ 逐字段直读）

| 对象 | 偏移 | 宽 | 用途/判据 | 读点（file） |
|---|---|---|---|---|
| `ctx = x25` | `+0x318` | ptr | **活跃 begin_in 实例**（每帧/每配置轮换） | `0xCEEFE4` |
| `ctx` | `+0x368` | ptr | "PAS 配置/请求对象"：`+0xC`=senStripNum、`+0x30/0x34/0x48/0x4C`、`+0x60/0x64/0x78/0x7C`、`+0x114`（busy/错误）、`+0x118`（u8 取反用）、`+0x11A`（门） | `0xCEF004`、`0xCF0588`、`0xCEF134` 等 |
| `ctx` | `+0x3E8` | ptr | 非空门（PAS 输入 buffer/描述符对象） | `0xCEF13C`、`0xCEF794`… |
| `ctx` | `+0x468` | ptr | 非空门 | `0xCEF144` |
| `ctx` | `+0x900` | ptr | 非空门（`0xCF0904` 附近有 `ldrh`+`+1` 计数） | `0xCEF14C` |
| `ctx` | `+0x9DD` | u8 | **`enable_pas_2nd_out`**：`w21 = (senStripNum==1)?0:!byte[+0x9DD]` | `0xCEF014` |
| `ctx` | `+0xB` | u8 | 模式字节（0/1/2；`>2` 走 `0xCF09F0` 分支）——**"按模式选表/选路"的实际判据** | `0xCEF02C` |
| `begin_in = [ctx+0x318]` | `+0xC98` `+0xCA4` `+0xCB0` `+0xCBC` | u8×4 | **4 路 `pas[i].output_enable` 门**。`+0xC98==0` ⇒ 立即 ret 0；`+0xCA4==0` ⇒ ret 0；`+0xCB0/0xCBC==0` ⇒ 只跑"前 2 路"路径 | `0xCEEFE8/0xCEFFF4/0xCEF01C/0xCEF024` |
| `begin_in`（间接经 helper） | `+0xC94..0xC9F`、`+0xE60..0xEF4`（calc 视角） | — | 输出描述符（peak/cdaf/pas[]/dfd_zm）= 由 `0x7AD010` 填（见 §4/§6） | `0x7AD010` 族 |
| 全局表 | `0x1_1D728000` 起的**字面量池**（file `0xCF2000–0xCF2140`） | — | 日志对象/字符串指针（0x1_1EBC9F58 等）+ **6 个 DRAM 全局缓冲指针**：`0x1_0FAB2970/0x1_0FAB2928/0x1_0FAB2918/0x1_0FAB2908/0x1_0FAB2910/0x1_0FAB2BE8`（◆ literal） | `0xCEF1D4`、`0xCF0548`、`0xCF0790`、`0xCF08C0` 等 |
| 全局量 | `[[0x1_178B95DC]]`（literal @file `0xCF2110`） | u32 | CE TOP ctrl 参数 `+0xC` 字节的 0/2 选择源（非 pd_pixel） | `0xCF0548–0xCF0560` |


### 2.3 入口快路径（◆，确定"为什么 CE 一个寄存器都不碰"）

```
ctx==NULL                          -> ret 0                     (0xCEEFE0)
[ctx+0x318] (begin_in)==?          ; ldrb w1,[x0,#0xC98]        (0xCEEFE4/E8)
pas[0].output_enable==0            -> ret 0                     (0xCEEFEC)
pas[1].output_enable(+0xCA4)==0    -> ret 0                     (0xCEEFF8)
pas[2]/pas[3] (+0xCB0/+0xCBC) 为 0 -> 只走"2 路"路径 0xCF0108     (0xCEF01C/24)
[ctx+0xB] > 2                      -> 0xCF09F0（另一分支）       (0xCEF02C)
```
⇒ **这是整条 CE/ISP PAS 配置链的总闸**。60p(h1v3) 下若 `begin_in` 这 4 字节是 0，后面 §4 全部 CE 配置**不会发生**（不是"配了没生效"，而是"根本没触发"——观测设计必须区分这三态）。

### 2.4 正常路径与 CE 配置块（◆）

1. `0xCEF038–0xCEF088`：两次 `BL 0xCEC550`（file helper），参数 = `[ctx+0x368]` 的 `+0x30/+0x34/+0x48/+0x4C`（第 1 路）与 `+0x60/+0x64/+0x78/+0x7C`（第 2 路），输出写栈上 `sp+0x10C/0x13C`；任一返回非 0 ⇒ 收尾返回（错误路径）。
   ◇ 语义 = **PAS 输入重叠区/输出区计算**（对应字符串 `isp_common_CalcPasInOverlapAndOutArea`），尚无直接名字证据。
2. `0xCEF134–0xCEF1B8`：取 `x20=[ctx+0x368]`，检查 `[ctx+0x3E8]/[ctx+0x468]/[ctx+0x900]` 非空；`w23=3`；`[x20+0x114]!=0` ⇒ 返回 3（busy）；否则两次 `BL 0xCEE6C0`（file `0xCEE6C0`，参数含 `+0x20/+0x40/+0x44`、`+0x50/+0x70/+0x74` 与 `sp+0x10C/0x10E` 的 u16）。◇ 语义 = **PAS 设置/SPT 下装**（候选 `isp_common_SetPasSpt`）。
3. `0xCEF1C4–0xCEF200`：若 `[ctx+0x7FC]!=0` ⇒ 用 `[ctx+0x368]` 与 `[[0x1_1D728000+0xE0]]` 做缓存比较，必要时 `BL curve 0xCA370A4` 更新 0x120 B 表（**"表"就在这里：不是 per-mode 常量表，而是运行期缓存对象**）。
4. `0xCEF200–0xCF0240`：大量统计/累加代码（含 `[0x1_1D728000+0xA0/0xA8/0xB0/0xE8/0xF8/0x110/0x128]` 全局、`ln`/`bfi`/查表），随后进入 **per-strip 循环**（2.5）。
5. **per-strip 循环（`0xCF0258–0xCF03B8`）**：`w25` 从 `ctx`/配置派生，每轮
   - `0xCF0350 BL AD1ED0(w25, &sp+0x510)`：CE **STAT PAS 每路配置**（见 §4）；
   - `0xCF0384 BL AD2660(w25, &sp+0x340)`：CE **STAT PAS 另一组参数**；
   - `0xCF03A0 orr [x0+0x89C], #2`（状态位）。
6. **CE TOP ctrl 配置块（`0xCF04C0–0xCF05B0`，仅在特定模式/分支到达）**：
   - 先 `BL AD09C0(w27, 1)`、`BL AD09C0(w27, 0)`、`BL AD0BE0(w27, 1)`（CE STAT PAS 块开/关/模式，见 §4.2）；
   - 在栈 `sp+0x20C` 拼 `pastop_ctrl` 参数（◆ 指令 + CE 错误串字段名双向印证）：
     `+0x00 pd_pixel = 1`（`0xCF0500` 硬编码）、`+0x04 mode = 1`（`0xCF0528` 硬编码）、
     `+0x08 pgain_mode = byte[[ctx+0x368]+0x118] ^ 1`（`0xCF050C–0xCF052C`）、
     `+0x0C = ([[0x1_178B95DC]]==0 ? 2 : 0)`（`0xCF0548–0xCF0560`）、`+0x10 int_mode = 2`（`0xCF0564`）、余 0；
   - `BL AD0D30(w27, &params)` = **`CE_STAT_PAS_TOP_Ctrl` 下装（pd_pixel/mode/pgain_mode/int_mode）**；
   - `BL AD2A10(w27, w26)`；再判 `[[ctx+0x368]+0x11A]!=0` 时 `BL AD1A60(w27, w26)`。
7. 收尾：按 `w23` 状态码 1..0x34 分派（`0xCF0918` 起 switch）写全局错误/计数并返回。

### 2.5 调用者 / 频率 / 时机（◆ 调用图，◇ 频率）

全镜像 BL/B 扫描（`deep_art/xref2.py`，编码级全量）结果：**只有 2 个直接调用点**：

| 调用点（file） | 所在函数 | 现场 | 调用后动作 |
|---|---|---|---|
| `0xDD010C` | 巨型 ISP 统计分派函数（最近 prologue `0xDC9F00`，`sub sp,sp,#0x150`；函数 >0x6200 B） | `mov x0,x20`；调用前 `bl 0x1134`（日志，line=0x44E） | `[x27+0x4B4]=w0`，`x27 = [x25+0xDA0] + x26*0xA18`（**每通道 0xA18 B 槽**） |
| `0xDDF8F0` | 另一路同构统计分派函数（prologue 在 0x8000 B 之外，函数更大） | `mov x0,x20`；`bl 0x1134`（line=0x33E） | 同上，槽基址同样 `[x25+0xDA0]+x26*0xA18` |

- 两个分派函数都是 **按统计类型 0..0x34 的大 switch**（`cmp w0,#n / b.eq` 链，file `0xDCFF00–0xDD00E8`、`0xDDF7xx`），即"**每帧/每统计请求**，由 ISP 统计任务按 stats-type 调一次"。
- 与模拟器实测吻合：unified REC+lens 态 `0xCEEE80` 入口 3240/5s（R529 §38.2、`work/s9port/sim/sim_rec_pd.md`）；`0xCEEFE4` 探针 3740/5s。**频率远高于视频帧率**（648/s 量级）⇒ 该函数在一帧内被多次调用（多通道/多统计请求），**不是"每帧一次"**。
- 时机：同步 BL，无回调注册；早于/独立于 AF 帧函数 `0x33C444`（模拟器 AF 站点 0 次、StatPas 高频，R529 §37）⇒ **CE 配置读取发生在 ISP 统计上下文，不是 AF 上下文**（这解释了为什么 O2/O3 在 AF 帧上下文写的 `begin_in+0xC98` 可能永远读不到——时序结论沿用 o4 §6，本任务补上"入口就在这个函数"的硬证据）。

### 2.6 模式选择：不是"选表"，是"选路"

函数内没有 per-mode 常量表索引；模式差异全部通过 **输入对象的标量**：
`[ctx+0xB]`（0/1/2）、`[ctx+0x368]+0xC`（senStripNum）、`[ctx+0x9DD]`（2nd out enable）、
`begin_in+0xC98..`（4 路 output_enable）、`[ctx+0x368]+0x114/0x118/0x11A`、4 个全局缓冲指针。
唯一"表"是 `0xCEF1E8` 处的 **0x120 B 运行期缓存对象**（guest 内比较/更新，不是镜像常量表）。

---

## 三、CE PAS/DMA 配置链（回答任务 2）

### 3.1 调用图（◆）

```
Isp_common_StatPas (file 0xCEEE80, ctx@x25)
├─ BL 0xCEC550 ×2        (PAS 输入重叠/输出区计算 helper, name 候选 CalcPasInOverlapAndOutArea) ◇
├─ BL 0xCEE6C0 ×2        (PAS 设置/SPT helper, name 候选 isp_common_SetPasSpt) ◇
├─ per-strip 循环:
│   ├─ BL AD1ED0(w=strip, &params)   CE_STAT_PAS_* 每路 (file 0xAD1ED0)
│   └─ BL AD2660(w=strip, &params)   CE_STAT_PAS_* 每路 (file 0xAD2660)
└─ 模式分支（0xCF04C0–0xCF05B0）:
    ├─ BL AD09C0(idx, 1) then (idx,0)   CE 寄存器 [PA 0x0D150000+0x20B4] 位操作 + 驱动 API
    ├─ BL AD0BE0(idx, 1)               同上；idx==8 有特殊路径
    ├─ BL AD0D30(idx, &pastop_ctrl)    ★ CE_STAT_PAS_TOP_Ctrl：pd_pixel/mode/pgain_mode
    ├─ BL AD2A10(idx, en)
    └─ BL AD1A60(idx, en)              (条件 [ctx+0x368]+0x11A != 0)
```
另有 `Isp_common_StatPas` 内 `BL AD1ED0/AD2660/AD09C0/AD0BE0/AD0D30/AD2A10/AD1A60` 的**全部调用点**：
`0xCF0350 / 0xCF0384 / 0xCF04D0 / 0xCF04DC / 0xCF04E8 / 0xCF0570 / 0xCF057C / 0xCF05A4`（◆）。

### 3.2 CE 访问器逐函数（◆ 入口/索引/寄存器，◇ 字段语义）

| 函数（file） | 入口签名 | 关键动作（◆） | 语义（◇） |
|---|---|---|---|
| `AD09C0` | `(w0=idx 0..7, w1=0/1)` | 取 `x21=[0x0D150000]`；`ldr w,[x21+0x20B4]; orr #0xC000; str`；`BL 0x8FD10(idx)`；`bfi w,#0xE,#2` 写回；`BL 0x8FD50(idx,val)` | CE STAT PAS 块"寄存器锁/域选择"两段式访问；`0xC000` = 2 位域选择，`bfi` 写 2（读回态） |
| `AD0BE0` | `(w0=idx 0..7/8, w1=0/1)` | 若 `w1==1` → `BL 0x8FE00(idx,&val)`；否则 `w1` 值经栈；错误日志 line 0x1C3D/0x1C48/0x1C4E；`w0==8` 有专门错误路径 | CE STAT PAS 某使能位写（idx=8 越界） |
| `AD0D30`（体在 `AD0D90`） | `(w0=idx 0..7, x1=&pastop_ctrl)` | `cmp w0,#7; b.ls` 进体；读 `[x1+0]/[+4]/[+8]/[+0xC]` 三态判据（0/1/其它）；拼 `sp+0x30` 命令块；`BL 0x8FEA0(idx,&blk)`；再拼 `sp+0x40` 寄存器镜像（含 `+0x14/+0x1C/+0x24/+0x2C==1 ? 0x1_0000_0000 : 0x1_0000_0000_00` 之类 64-bit 字面组合）；`BL 0x8FF60(idx,&blk2)`；错误日志 line 0x1C7A/0x1C85/0x1C90/0x1C9A/0x1CA8/0x1CD8 | **`CE_STAT_PAS_TOP_Ctrl` 下装器**（138 §B4 的 `pd_pixel/mode/pgain_mode` 就是从 `pastop_ctrl` 结构拷进 CE 命令块） |
| `AD2A10` | `(w0=idx, w1=en)` | 三段 `cmp` 链 + 逐字段 `str` 到命令块 | CE STAT PAS 输出/使能相关 |
| `AD1A60` | `(w0=idx, w1=en)` | 同上（被 `CF05A4` 与 CE 初始化 `DC1950/DC1A14/DC1A48/DC1A74` 调用） | CE STAT PAS 初始化/收尾 |
| `AD1ED0` | `(w0=idx 0..7, x1=&params)` | 读 `[x1+0]`（0/1）、`[x1+4]`（0/1/2/3）→ `sp+0x58/0x5C` 命令块；错误日志 line 0x2171/0x2196 | **每路 CE_STAT_PAS "Start_Write"/area**（对应字符串 `CE_STAT_PAS_Start_Write: mode = %d`） |
| `AD2660` | `(w0=idx 0..7, x1=&params)` | 读 `[x1+0]/[+4]/[+8]` 三态；`idx&0xFFFF` bit 判断；拼 `sp+0x50` 块；line 0x227E | 每路 CE_STAT_PAS 另一组参数（面积/几何候选） |

**CE 硬件面（◆）**：`AD09C0` 内 `ldr x21,[file 0xAD0BC0]`，该字面量 = **`0x0D150000`**（CE 寄存器窗口基址）；
随后 `[x21+0x20B4]`（**PA `0x0D1520B4`**）为 STAT PAS 控制/状态寄存器。其余下装走
file `0x8FD10 / 0x8FD50 / 0x8FE00 / 0x8FEA0 / 0x8FF60` 的 CE 驱动 API（app 内即"CE 驱动/低层"模块，非 RTOS）。

### 3.3 `pd_pixel` 谁写、值从哪来（◆ 代码位置 / ◇ 字段映射）

- **写者 = `Isp_common_StatPas` 自己**，且全镜像只有这一个写者：BL 交叉引用显示 `AD0D30` 的
  **唯一调用点 = file `0xCF0570`**（◆）。它在 `sp+0x20C` 拼 `pastop_ctrl`，然后
  `AD0D30(w27,&params)` → CE 驱动 API（file `0x8FEA0`/`0x8FF60`）→ CE 寄存器。
- 字段名有**双向硬证据**（◆）：AD0D30 的错误日志按字段打印，其字面量池（file `0xAD1000+0x1F0..0x218`）依次为
  `"CE_STAT_PAS_TOP_Ctrl: unit_num = %d"`、`"pastop_ctrl->pd_pixel = %d"`、`"pastop_ctrl->mode = %d"`、
  `"pastop_ctrl->pgain_mode = %d"`、`"IM_PRO_PASTOP_Ctrl ret = %d"`、`"pastop_ctrl->int_mode = %d"`；
  对应指令读 `[x19+0x00]/[+0x04]/[+0x08]/[+0x10]`（`0xAD0E50/E94/EDC/104C`）⇒ **pd_pixel=+0x00, mode=+0x04,
  pgain_mode=+0x08, int_mode=+0x10**。
- 值来源（◆ 指令，见 §2.4-6）：`pd_pixel=1`（常量）、`mode=1`（常量）、`pgain_mode=!byte[[ctx+0x368]+0x118]`、
  `+0x0C=(global==0?2:0)`、`int_mode=2`。
  ⇒ **`pd_pixel` 在这条路径里与 h1v3/SDM/帧率无关（恒 1）**；60p 的问题不是"pd_pixel 值错"，
  而是"**根本没执行到 AD0D30**"（入口 4 使能门/中间模式门）。
- `begin_in+0xB64 (sdc_pdaf_enable)` **不在本函数读取**（§一 更正）⇒ 不参与任何 TOP ctrl 字段判定。

### 3.4 `pas_info[].address_lsi` / DMA 描述符：写者仍 ○（但范围已收窄）

- 138 的串 `write_pas_in->pas_info[pas_idx].{format,address_lsi,lineoffset_byte,size_pix}`
  在 file `0x1D1FE38–0x1D20199` 区（V2.7 本轮复扫仍在同一邻域）——那只是 **dump/打印族**。
- 本任务核对：`Isp_common_StatPas` 调用的 7 个 CE 访问器**没有一个**写 `address_lsi` 语义的字段
  （它们只写 CE 寄存器与命令块；`AD1ED0/AD2660` 的 params 里是 mode/area 类标量）。
- 候选填充面（下一轮定向）：① `0x7AD010` 的兄弟函数（同模块，dump 打印器 `0x4D7580/0x4CF180` 的
  `format/address_lsi/lineoffset_byte/size_pix` 字段序）——找"同结构、写侧"的函数（写 `str x,[+addr]`
  且值形如 `PA=VA+0x3_00000000` 或来自 `[ctx+…]` 缓冲指针）；② CE 驱动 API `0x8FF60` 的参数块
  （若 address 由驱动侧填，则 app 只给 buffer 指针/句柄）。**不允许盲写 address_lsi**（DMA 写飞）。

---

## 四、PD 主数据生产者：`ctx+0xAEAC`（回答任务 3）

| 层 | 结论 | 证据 |
|---|---|---|
| app（compress_pr） | **无写者**（编码级穷尽） | o4 §3.3（8 种指令形式的负证明，本任务复核一致）；`Isp_common_StatPas` 全函数只读 `ctx` 各字段，无 `ctx+0xAEAC` 写 |
| RTOS（program#0） | **无 PAS/PD 配置与写者** | ◆ 本轮：`strings rtos_from_program.bin` 对 `sdc_pdaf_enable/StatPas/pas_info/pd_pixel/address_lsi/PAS` **全 0 命中**，仅 `ISPDAF`（`rtos` 侧 ISPDAF 事件名，非配置面） |
| CE 硬件 DMA | **生产者在 CE/PAS DMA 引擎**：`pas_info[].address_lsi` 描述的目标地址 = `ctx+0xAEAC` 所在 DRAM 缓冲；CE 收统计请求后 DMA 写入 | ◇ 强推断：①app 无写者 ②RTOS 无写者 ③`Isp_common_StatPas` 只"配置/求和"不写 PD 主数据 ④历史上 `ctx+0xAEAC` 数据只在录制中出现、旧快照 `0x37DC50` 拷它 |
| 跨组件指令 | app → **CE 驱动 API（同镜像低层，file `0x8FD10/0x8FEA0/0x8FF60`）** → CE 硬件；**不是** RTOS syscall/thunk（RTOS 侧 0 字符串），也**不是**共享内存结构体直接写（app 无 writer） | ◆ 调用图 + 字符串负证据 |
| 触发条件 | ① `Isp_common_StatPas` 通过入口 4 使能门 ② `AD0D30` 下装 TOP ctrl（pd_pixel≠0） ③ `AD1ED0/AD2660` 下装每路参数（strip 数 = `[ctx+0x368]+0xC`）④ 请求结构 `address_lsi` 指向有效 DRAM 缓冲 | ◇ 由链路顺序推出 |

**由此得到可证伪因果**：若 60p 的 `begin_in+0xC98..` 有 0 ⇒ `Isp_common_StatPas` 入口即返回
（模拟器可数 `0xCEEFE4` 之后是否到达 `0xCF04D0`）⇒ CE 不产 PD ⇒ `ctx+0xAEAC` 不更新 ⇒ PD 环空。
若 4 使能全 1 但 `AD0D30/AD1ED0` 仍不被执行 ⇒ 断在 `[ctx+0xB]`/`[ctx+0x368]+0x114`/`+0x900` 等中间门。

---

## 五、30p vs 60p(h1v3) 配置差异（回答任务 4）

h1v3（SDM10/h=1/v=3，七件套）本身**没有改任何 CE/ISP PAS 代码或常量表**（mode7 清单全部是
SDM/ims/TG/VdOut/T0/descriptor/bigcfg 数据）。因此 60p 的"少配/错配"只能来自**上游输入差异**：

| # | 字段/环节 | 30p（SDM18 类） | 60p h1v3（SDM10 h=1 v=3） | 影响 | 等级 |
|---|---|---|---|---|---|
| D1 | `begin_in+0xC98/CA4/CB0/CBC`（4 路 output_enable） | 由 `0x7AD010` 填充点从 mode 配置对象写 | 同一填充点，但**是否在 60p 视频请求路径执行 ○**；h1v3 没碰它 | 若为 0 ⇒ Isp_common_StatPas 入口直接返回 ⇒ **CE 完全不下装**（第一断点） | ◆门/◇60p值 |
| D2 | `senStripNum = [ctx+0x368]+0xC` | v 小（1 路） | **v=3 ⇒ 可能 3 路**；per-strip 循环/面积配置链在 3 路下的行为**从未验证** | 路数不匹配 ⇒ 面积/Start_Write 参数错 ⇒ CE 统计区域错/空 | ◇ |
| D3 | `ctx+0xB` 模式字节 | 同一套 0/1/2 | h1v3 时是否变化 ○ | 可能走 `0xCF09F0` 分支（跳过 TOP ctrl 块） | ○ |
| D4 | `pd_pixel`（TOP ctrl `+0x00`） | **恒 1**（`0xCF0500` 硬编码） | **恒 1**（同代码、唯一写者） | 不是 60p 差异点；差异在"是否执行到该块" | ◆ |
| D5 | 4 个全局 DRAM 缓冲区指针（`0x1_0FAB29xx`） | 同 | h1v3 不改代码，指针由运行期请求给 | 若 60p 请求未给/给错 → 写入别处 | ○ |
| D6 | `pas_info[].address_lsi` | 由请求结构给 | 同（app 无写者） | 若 60p 请求未注册 buffer ⇒ DMA 无目标 | ○ |
| D7 | `sdc_pdaf_enable (begin_in+0xB64)` | 138 的 C1/C2 门 | h1v3 未开（taskB §1.2 结论） | 但**不影响 Isp_common_StatPas**（§一 更正），影响状态机/事件侧 | ◆ |
| D8 | `enable_pas_2nd_out ([ctx+0x9DD])` | 同 | 同 | 影响是否走 2nd-out 路径分支 | ◆读点/◇值 |

**最可操作的 A/B 判据（离线下一步优先）**：在同一函数里比较 30p/60p 的**实际到达深度**：
`0xCEF054`（第 1 次 helper 后）→ `0xCF0350`（AD1ED0 per-strip）→ `0xCF04D0`（AD09C0）→ `0xCF0570`（AD0D30）。
哪一级是 0，就锁定哪一级的上游字段（D1/D2/D3）。

---

## 六、语义正确修法 + 验证判据（回答任务 5）

### 6.1 修法（按"语义正确"排序，禁止盲写 CE/DMA）

| 优先级 | 修法 | 为什么语义正确 | 风险 |
|---|---|---|---|
| **F1** | **让 `begin_in` 的 PAS 输出描述符在 60p 视频请求路径被正常填充**：确认 `0x7AD010`（唯一填充点）在 60p REC 请求时被执行；若路径不经过，则修 **调用侧条件**（把 60p 请求接入该 builder），而不是直接写 `+0xC98=1` | 4 使能是 `Isp_common_StatPas` 的入口门，且填充器无 h/帧率判据 ⇒ 属于"模式数据没带进来" | 中：调 builder 可能有副作用（一次性门 `[A+0x198]`）；须单变量 |
| **F2** | **修 strip 数/面积链**：核对 h1v3 `v=3` 下 `[ctx+0x368]+0xC` 的实际值，与 `AD1ED0/AD2660` 支持的 idx 范围（0..7）和 area 参数比对；必要时按 v=3 填正确 area 表（来源 = `0x7AD010` 写入的 begin_in 字段，不是新常量） | 避免"3 路被当 1 路配置" | 中低：只改数据 |
| **F3** | 只在 F1/F2 都确认执行、TOP ctrl 仍不下装时，才动 `[ctx+0x368]+0x114/+0x11A`、`+0x9DD` 等中间门输入 | 依次定位，不做"多假设同轮" | 高（改了顶层 ctrl/状态机影响所有统计） |
| **禁止** | 直接写 CE `pd_pixel`/`address_lsi`/DMA 描述符；事后读 DRAM 判字段；同轮改多个变量 | DMA 写飞/被清；违反项目铁律 | — |

### 6.2 观测设计（必须"录制中采样"，能区分三态）

| 观测点 | 采样内容 | 区分 |
|---|---|---|
| `0xCEEFE4/0xCEEFE8`（hook，lens/正常 REC 态） | `[x25+0x318]`（begin_in）、`[begin_in+0xC98/CA4/CB0/CBC]` | 没触发 / 触发但 4 使能=0 / 使能非 0 |
| `0xCF0350`（AD1ED0 调用前） | `w25`(strip idx)、`&sp+0x510` 的 mode 字段、`[ctx+0x368]+0xC` | per-strip 链是否到达 / strip 数 |
| `0xCF04D0 / 0xCF0570` | 到达计数（AD09C0/AD0D30 是否被调） | 模式分支是否选中 |
| `AD0D30` 入口（file `0xAD0D30`） | `w0`(idx)、`[x1+0/4/8/0xC]`、后续 `[PA 0x0D1520B4]` 值 | 下装前值 / 下装后值（**CE 寄存器读回**） |
| `0x37DC50` 快照 / `ctx+8`（PD 帧号） | 录制中采样帧号与 `ctx+0xAEAC` 是否被 CE DMA 改 | 数据层是否真的产数 |
| 判据 | ①未触发：`0xCEEFE8` 处即返回，`0xCF0350` 计数=0；②触发没生效：AD0D30 被调但 `[PA 0x0D1520B4]`/PD 帧号不变；③生效被清：PD 帧号递增但环空/AF 门不调用 | — |

> 注：以上全部为**下一轮上机计划**，本任务未上机、不需要 `lumix_test_gate`。上机前按六门重新提交（含回滚：拔电池/写回原字节；cave 台账严格按 `port/ROADMAP.md`）。

---

## 七、证据等级与未闭环

| 结论 | 等级 |
|---|---|
| `0xCEEE80` = `Isp_common_StatPas`（函数体 0x4DA0 B，2 个调用点，入口 4 使能门） | ◆ |
| CE 调用图（AD1ED0/AD2660/AD09C0/AD0BE0/AD0D30/AD2A10/AD1A60 + file 0x8FD10/0x8FE00/0x8FEA0/0x8FF60） | ◆ |
| CE 寄存器窗口 PA `0x0D150000`（`+0x20B4` = STAT PAS 控制/状态） | ◆ 字面量 |
| `AD0D30` = `CE_STAT_PAS_TOP_Ctrl` 下装器；pd_pixel 值来自 `0xCF04C0` 块参数 | ◇（结构/字段映射） |
| `begin_in+0xC98..` = 入口门；`+0xB64` 不被本函数读（更正历史） | ◆ |
| 模式选择 = `ctx+0xB`/senStripNum/2nd-out/4 使能，无 per-mode 表 | ◆ |
| 30p/60p 差异候选 D1–D8（尤其 v=3→strip 数） | ◇ |
| `pas_info[].address_lsi` 写者 | ○（范围已收窄到 CE 请求结构/驱动 API） |
| `ctx+0xAEAC` 生产者 = CE DMA | ◇（app/RTOS 双负证据） |
| F1/F2 修法有效性 | ○ 待上机 |

**未闭环（按优先级）**：
1. `begin_in+0xC98..` 在 **60p 真机**的实际值（模拟器 lens 态=1，R529 §38.2，但真机未采）；
2. `[ctx+0x368]+0xC`（senStripNum）在 h1v3 下的真值 + `AD1ED0/AD2660` 的 area 参数含义；
3. `write_pas_in` 请求结构填充者（`address_lsi` 写者）——建议定向扫描：以 `0x4D7580/0x4CF180` dump 的字段序为模板，找"写侧同结构"函数（`str` 到 `+addr` 且值来自 buffer 指针/`+0x3_00000000`）；
4. ~~`AD0D30` 参数 `+0xC` 是否真为 `pd_pixel`~~ **已闭环**：字段名/偏移由 AD0D30 自身错误串字面量双向印证，pd_pixel=+0x00 且本路径恒 1（◆）。

---

## 附：本任务产物

- `work/s9port/open/deep_ce_isp.md`（本文）
- `work/s9port/open/deep_art/statpas_full.txt`（0xCEEE80 全函数 3092 行反汇编）
- `work/s9port/open/deep_art/ce_0d90.txt / ce_09c0.txt / ce_0be0.txt / ce_0d30.txt / ce_1ed0.txt / ce_1a60.txt / ce_2660.txt / ce_2a10.txt`（CE 访问器）
- `work/s9port/open/deep_art/builder_fill.txt`（0x7AD010 填充器 270 条）
- `work/s9port/open/deep_art/xref2.py / scan2.py / d5.py`（可复跑的全镜像 BL/B 交叉引用与反汇编工具）

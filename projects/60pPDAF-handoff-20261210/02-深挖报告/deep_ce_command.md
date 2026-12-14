# DEEP-CE-COMMAND · 视频请求（pas=1）→ CE/PAS 提交链全解、断点排序与 S9 对照

> 子代理 `deep-ce-command`，2026-12-10 10:30–11:3x（时间盒 60 min，**纯离线**）：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）、
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1，36,127,440 B，VA 基址 `0x1_1C336000`）及既有报告/产物；
> **未连相机、未碰 USB、未跑模拟器、未写任何字节** ⇒ 无上机动作，不涉及 `lumix_test_gate`。
> 换算：**file = VA − 图像基址**；**PA = VA + `0x3_00000000`**；低地址 MMIO（`0x16000000`/`0x0D150000`）就是字面量本身。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 产物：本文件；可复跑见 §十一。

---

## 〇、一句话结论（给 lead）

1. **真正的视频请求不是 `P=0x1_16E63700`（calc_in），而是 capture monitor 的 plan（`begin_in` 形）。**
   `P+0xE64` 那条线（builder `0x847CB0`）**不在 CE 消费链上**：它唯一的 CE 候选读者 `0x4A5784` 是 debug 字段打包器（deep_s9_submit ◆），
   P 整条请求的 pas 在**所有视频模式都是 0**。真正走到 CE 的是 **plan+`0xC98/CA4/CB0/CBC` = `!eep_fix+0x188D8.bit13` = 1**（视频路径唯一构建者 `0x89BE60`）。
   ⇒ **"视频请求 pas=1" 在 30p/60p 之间没有差别（◆ 常量链，无 h/SDM/帧率判据）**，请求层不是 60p 断点。
2. **提交链已闭合到 CE 寄存器写（◆）**：
   plan → thunk `0x8CB110` → `ISP_BeginCapturingFrame 0xD3B080`（memset 0x22B8 + memcpy plan 0xD20）
   → **提交/End 函数 `0xD3F920`**：把记录指针写 `param+0x40`、**把 `record+0x1C68`（PAS 请求描述符）写 `param+0x90`**（前提 `u32[record+0x1C6C]≠0`），
   再遍历 `record+0xC98..0xCC8` 的 4 路 pas 使能（`0xD40A1C`），最后 `bl 0xFFD350(param)` **投递请求**；
   → 统计线程 `0xDE70B0`：`bl 0xFFD8C0` 取请求 → `bl 0xDC9F00`；
   → 分派器 `0xDC9F00`：`[param+0x40]→[stats_ctx+0x318]`（`0xDCA3AC`）、`[param+0x90]→[stats_ctx+0x368]`（`0xDCA490`）→ `mov x0,x20; bl 0xCEEE80`（`0xDD010C`）；
   → **`Isp_common_StatPas 0xCEEE80` = 唯一把 pas 使能"变成动作"的函数**：入口 `0xCEEFE8` 读 `[ctx+0x318]+0xC98`（+`0xCA4/+0xCB0/+0xCBC` 分档），
   任一为 0 直接 ret 0（CE 一个寄存器不碰）；通过后 per-strip `[ctx+0x368]+0xC` → `AD1ED0/AD2660`，模式分支 → `AD09C0/AD0BE0/AD0D30/AD2A10/AD1A60`；
   → **CE 驱动 API 真地址 = file `0x108FD10 / 0x108FD50 / 0x108FE00 / 0x108FEA0 / 0x108FF60`**（旧报告写的 `0x8FD10…` 全部漏了 `0x1000000` 位，**勘误见 §四**），
   它们直接 `str` **CE MMIO：基址 `0x16000000`，unit 页 = `0x16030000 + idx*0x1000`（idx 0..7）**。
3. **`pas[i].output_enable` 本身不写进任何 CE 字段**：它只做两件事——①End 里"有 PAS 对象才继续"的检查（`0xD40A24`）；②StatPas 的入口门。
   真正决定 CE 配什么的字段是 **`[ctx+0x368]` = `param+0x90` = `record+0x1C68`**（PAS 请求描述符，其中 `+0xC` 就是 senStripNum）。
4. **断点排序（静态）**：**B1 最可能 = `record+0x1C68` 这个 PAS 描述符块在 60p 下无效/内容没跟上**（`+0x1C6C` 状态字为 0 ⇒ 请求里 `param+0x90=NULL` ⇒
   统计侧 `[ctx+0x368]` 无有效配置）；其次 B2 = 活跃记录不是视频 plan（`[ctx+0x318]+0xC98=0` 入口 ret）；再次 B3 = 通过入口后的中间门（`ctx+0x3E8/0x468/0x900` 空、`+0x114` busy）。
   **`record+0x1C68` 在 app 内无填充者（Begin 刚 memset 0x22B8、只 memcpy 0xD20；`movz #0x1C68/#0x1C6C` 全镜像 0 命中）⇒ 生产者在本 app 之外（RTOS/ISP/CE）**，与 `ctx+0xAEAC` 同类跨组件面。
5. **S9 对照（◆ 逐指令）**：本链 **S5/S9 完全同构、同偏移**：plan 构建者 `0x89BE60↔0x8C4ED0`、Begin `0xD3B080↔0xD59F80`、
   提交/End `0xD3F920↔0xD5EA90`（`param+0x90 ← record+0x1C68` 的填充点 S5 `0xD40758` / **S9 `0xD5F8E0` 指令序列逐条相同**、含同一 `0x1C6C` 状态字门）、
   pas 遍历 S5 `0xD40A1C` ↔ S9 `0xD5FBA4`、投递 S5 `0xFFD350` ↔ S9 `0xFF69B0`、StatPas 入口 S5 `0xCEEE80` ↔ S9 `0xD0E3C0`（门 `0xCEEFE8↔0xD0E528`，含 `[x24+0x368]+0xC` 同读法）。
   ⇒ **S9 60p 有 PDAF 不能归因于这条链的代码差异**；剩余差异只能是**数据**：SDM v（S9 60p SDM24 **v=1**；S5 h1v3 SDM10 **v=3**，strip 数 1↔3）
   与"谁生产 `record+0x1C68` 描述符"。

---

## 一、历史遍历（六道门 ① 产出）

实读：`analysis/534`（§一/§八/§九/§十/§十一）、`work/s9port/open/deep_ce_isp.md`、`deep_video_builder.md`、
`deep_record_fill.md`、`deep_s9_submit.md`、`o4_ce_data.md`、`work/s9port/port/ce_pas.md`、`port/ROADMAP.md`、
`analysis/328-CE输入面积的定位.md`（§⑤ CE MMIO 基址）、`analysis/529` 相关段（经上述报告转引）。

| 症状/地址 | 历史结论 | 已证伪? | 与本例异同 |
|---|---|---|---|
| `P+0xE64`（calc_in pas[0]）/ builder `0x847CB0` | "视频请求不请求 PAS 输出"（534 §一）；writer 全 0 | 未证伪 | **本轮再定性**：P 不是 CE 消费链对象（读者 `0x4A5784` 实为 debug 打包器）⇒ 该层**与 60p 无关**，不要再当断点 |
| `begin_in+0xC98..` = 4 路 pas 使能 | S5 值来自 `!eep bit13`，构建者 `0x89BE60` 指针算术写（deep_record_fill ◆） | 未证伪 | 采信；本轮给出它在**下游的两个消费点**（End 检查 + StatPas 门） |
| 8 条 Begin 提交路径只有视频路径填 pas | deep_record_fill §〇-4 ◆ | 未证伪 | 采信；本轮补"哪条记录会成为 `[ctx+0x318]`"只能运行期定（L0） |
| `Isp_common_StatPas 0xCEEE80` 入口 4 使能门 | deep_ce_isp §2.3 ◆ | 未证伪 | 采信并复核字节；本轮补**上游 `ctx+0x318` 从哪来**（`param+0x40`）与**`ctx+0x368` 从哪来**（`param+0x90`） |
| CE 驱动 API = `0x8FD10/0x8FD50/0x8FE00/0x8FEA0/0x8FF60` | deep_ce_isp §3.2；o4 §4 | **本轮证伪（地址错）** | 真地址 `0x108FD10…`（差 `0x1000000`）；见 §四 |
| `0x4A56E0` 区 = CE 串行化读 `P+0xE64` | 534 §一第 20 行 | **已证伪**（deep_s9_submit §六 D8：`0x4A5784` 是 `mov w1,#0xe60; strh …` 的字段打包） | **534 该行仍引用旧结论，应改** |
| `pd_pixel` 由读出模式给、h1v3 未重填 | 138 §B4 / o4 §4.2 | 未证伪 | 本轮复核：**该路径硬编码 1**（`0xCF0500`）⇒ 60p 不是"pd_pixel 值错"，是"到不了/描述符错" |
| `pas_info[].address_lsi` 写者 | ○（o4 §4.1-5；deep_ce_isp §3.4） | 未闭环 | 本轮把范围再收窄：**整条 请求→投递→分派→StatPas→CE 访问器 链内 0 处读写 `address_lsi`**（§六） |
| `record+0x1C68` / `record+0x1C6C` | 未见任何报告 | — | **本轮新增**：PAS 描述符子块 + 其状态字；跨组件生产者假设 |
| 事后读 DRAM 判运行期字段 | 已证伪（529 §31.2） | ◆ 证伪 | 本文所有采样均要求"录制中采样" |

---

## 二、请求→CE 提交链全图（◆，逐指令）

> 记 `stats_ctx = 0x1_17CDA6F8 + ch*0xA18`（S5；deep_ce_isp §2.5 模拟器实测；`ctx` = `x25/x20`）。
> 记 `record` = ISP BeginCapturingFrame 记录池成员（0x22B8 B，池基 `0xD3F860/868/870/878/880` 字面量）。

### 2.1 A 段：视频 plan 的 pas 写入（请求层，30p/60p 相同）

```
capture_seq_monitor 0x89C0E0（VdOut 链 0x8402F0→0x89F2A0→ 本函数）
  0x89F898: eor x1,x0,#0x2000 ; ubfx w1,w1,#0xD,#1     ; x0 = eep_fix+0x188D8 = 0x0713 ⇒ !bit13 = 1
  0x89F89C/8A0-8AC: strb w1,[sp,#0x194..0x197]         ; capture_ctx(sp+0x158)+0x3C..0x3F
  0x89C524: bl 0x89BE60                                ; begin_in 构建者，x3 = plan+0xBDC
    0x89BFEC: add x0,x19,#0xbc                          ; dest = plan+0xBDC+0xBC = plan+0xC98
    0x89BFF0: ldrb w2,[x1],#1                           ; 源 = ctx+0x3C 起 4 字节（=1）
    0x89BFF4: strb w2,[x0]                              ; plan+0xC98 = 1
    0x89BFF8: stp wzr,wzr,[x0,#4]                       ; +0xC9C..+0xCA3 清 0
    0x89BFFC: add x0,x0,#0xc ; 0x89C000 cmp x0,x3 ; 0x89C004 b.ne  ; → +0xCA4/+0xCB0/+0xCBC
```

⇒ **plan+`0xC98/CA4/CB0/CBC` 全 = 1**，来源是常量 EEPROM 位，**函数内 0 处 h/SDM/帧率/SDM 判据**（◆）。

### 2.2 B 段：Begin 建记录 → 提交/End 打包请求（◆）

```
thunk 0x8CB110 (13 条，x1=plan, x2=outblock) → b 0xD3B080 (ISP_BeginCapturingFrame)
 0xD3B4EC: mov x2,#0x22b8 ; 0xD3B518 bl memset(record,0,0x22B8)     ; ★记录先整块清 0
 0xD3B51C: mov x2,#0xd20  ; 0xD3B528 bl memcpy(record, plan, 0xD20) ; ★只拷 plan 前 0xD20（含 +0xC98）

thunk 0x8CB210 → 0xD3F920（提交/End）
 0xD40650: add x19,x24,#0xc98 ; add x28,x24,#0xcc8                 ; record 的 4 路 pas 区间
 0xD4066C-0xD40680: x1=[sp+0x70]=param
      [param+0x10]=w22, [param+0x14]=[x20+4], [param+0x30]=x20, [param+0x38]=x23
      0xD40680: str x24,[x1,#0x40]                                  ; ★param+0x40 = record
 0xD40684-0xD4076C: record 的各"有状态字才给指针"子块 → param
      +0x48←record+0xD20 (若 u32[+0xD24]≠0)   +0x50←record+0x1020 (若 +0x1024≠0)
      +0x58←record+0x10E0                     +0x60←record+0x1138 … +0x88←record+0x13C4
      0xD40758: mov x9,#0x1c68 ; 0xD4075C add x0,x24,x9
      0xD40760: ldr w2,[x24,#0x1c6c] ; 0xD40764 cmp w2,#0
      0xD40768: csel x0,x0,xzr,ne
      0xD4076C: str x0,[x1,#0x90]                                  ; ★param+0x90 = record+0x1C68（PAS 描述符，+0x1C6C 无效则 NULL）
 0xD40A1C: ldrb w0,[x19]           ; pas[i].output_enable
 0xD40A20: cbz  w0, 0xD40A2C       ; =0 → 下一个
 0xD40A24: ldr  x0,[x1,#0x90]      ; PAS 描述符
 0xD40A28: cbz  x0, 0xD40D8C       ; ★NULL → 0xD40D8C：打日志 line=0x21A 后回 0xD40A2C 继续（不中止、不阻止投递）
 0xD40A2C: add x19,#0xc ; cmp x19,x28 ; b.ne 0xD40A1C
 0xD40A38-0xD40A44: 拷 [x20]/[x20+4] → [x23]
 0xD40A4C: bl 0xFFD350              ; ★投递请求（x1=param；msg 类型 w0=0）
```

> **语义（◇）**：pas 使能 = "本帧要 PAS 统计"；`record+0x1C68` = 该统计的**请求描述符**（`+0` mode、`+4` 状态/计数、`+0xC` senStripNum …）。
> pas=1 但描述符 NULL 时，固件只打日志、仍投递 —— 于是下游拿到 `param+0x90=NULL`。

### 2.3 C 段：统计线程收请求 → 分派 → StatPas（◆）

```
统计线程函数 0xDE70B0（stp x19..；x19=sp+0x60）
 0xDE70EC: str xzr,[x19,#-0x10]! ; 0xDE70F4 mov x1,x19 ; 0xDE70FC bl 0xFFD8C0   ; 取请求（w0=1,w2=-1）
 0xDE732C: ldr x28,[sp,#0x60]
 0xDE7330: mov x1,x28 ; 0xDE7334 bl 0xDC9F00                                   ; ★分派器
（同族第二处：0xDE94C0/0xDE94C8；S5 两个分派函数 = 0xDC9F00 / 0xDDF8F0，deep_ce_isp §2.5）

0xDC9F00(x0=stats_type, x1=param)
 0xDCA3AC: ldr x0,[x19,#0x40] ; 0xDCA3B0 str x0,[x20,#0x318]   ; ★[stats_ctx+0x318] ← record
 0xDCA3B4: ldr x1,[x19,#0x48] ; 0xDCA3B8 str x1,[x20,#0x320]
 0xDCA48C: ldr x1,[x19,#0x90] ; 0xDCA490 str x1,[x20,#0x368]   ; ★[stats_ctx+0x368] ← record+0x1C68（PAS 描述符）
 …（0xDCA3B4–0xDCA4DC：param 每个指针/字段按表拷到 stats_ctx，无模式判据）
 0xDD0108: mov x0,x20 ; 0xDD010C bl 0xCEEE80                   ; ★Isp_common_StatPas(stats_ctx)
 0xDD0114: mov x2,#0xa18 ; 0xDD0118 madd x27,x26,x2,x1 ; 0xDD011C str w0,[x27,#0x4b4]  ; 每通道槽
```

### 2.4 D 段：StatPas 把 pas 使能变成 CE 动作（◆）

```
0xCEEE80(x25 = stats_ctx)
 0xCEEFE0: cbz x25 → ret0
 0xCEEFE4: ldr x0,[x25,#0x318]        ; begin_in = 活跃记录
 0xCEEFE8: ldrb w1,[x0,#0xc98]        ; ★pas[0].output_enable
 0xCEEFEC: cbz w1 → ret0              ; ★入口门：CE 一个寄存器都不碰
 0xCEEFF0/4: ldrb w24,[x0,#0xca4] ; cbz → ret0
 0xCEEFFC-0xCEF018: w21 = (senStripNum==1)?0:(!byte[ctx+0x9dd])
 0xCEF004: ldr x3,[x25,#0x368]        ; ★PAS 描述符（无 NULL 检查，直接 ldr 下面）
 0xCEF008: ldr w22,[x3,#0xc]          ; ★senStripNum
 0xCEF01C: ldrb w1,[x0,#0xcb0] ; cbz → 走 2 路
 0xCEF024: ldrb w19,[x0,#0xcbc] ; cbz → 走 2 路
 0xCEF02C: ldrb w4,[x25,#0xb] ; cmp #2 ; b.hi 0x1D7259F0   ; 模式字节>2 另分支
 0xCEF038-0xCEF088: bl 0xCEC550 ×2（PasInOverlap/OutArea helper，参数 = [ctx+0x368]+0x30/34/48/4C、+0x60/64/78/7C）
 0xCEF134-0xCEF1B8: 检查 [ctx+0x3E8]/[ctx+0x468]/[ctx+0x900]≠0；[x20+0x114]≠0 → 返回 3(busy)；bl 0xCEE6C0 ×2
 0xCF0258-0xCF03B8: per-strip 循环（w25）：0xCF0350 bl 0xAD1ED0(idx,&sp+0x510)；0xCF0384 bl 0xAD2660
 0xCF04C0-0xCF05B0: 模式分支 → CE TOP ctrl 块（仅部分模式到达）：
     0xCF04D0 bl 0xAD09C0(w27,1) ; 0xCF04DC bl 0xAD09C0(w27,0) ; 0xCF04E8 bl 0xAD0BE0(w27,1)
     0xCF0500: mov w0,#1 ; str w0,[sp,#0x20c]              ; ★pd_pixel = 1（硬编码）
     0xCF050C: ldrb w0,[x28,#0x118] ; eor w0,w0,w26(=1) ; 0xCF052C str w0,[sp,#0x214]  ; pgain_mode = !byte[ctx+0x368+0x118]
     0xCF0528: str w26(=1),[sp,#0x210]                     ; mode = 1（硬编码）
     0xCF0548-0xCF0560: [sp,#0x218] = ([[0x1_178B95DC]]==0 ? 2 : 0)
     0xCF0568: str w0(=2),[sp,#0x21c]                      ; int_mode = 2
     0xCF0570: bl 0xAD0D30(w27,&params)                    ; ★CE_STAT_PAS_TOP_Ctrl 下装
     0xCF057C: bl 0xAD2A10(w27,w26)                        ; CE STAT PAS 输出/使能
     0xCF0588/90: [ctx+0x368]+0x11a ≠0 → 0xCF05A4 bl 0xAD1A60(w27,w26)
```

### 2.5 E 段：CE 访问器 → CE 驱动 API → CE MMIO（◆，地址勘误）

| CE 访问器（file） | 它调的"CE 驱动 API"真地址（file） | 写入的 CE 侧位置 |
|---|---|---|
| `AD09C0`（`0xAD09C0`） | `0x108FD10(idx)`、`0x108FD50(idx,val)`；另直接读写 **`[0xD150000+0x20B4]`**（misc 域控制：`orr #0xC000` → 调 API → `bfi #14,#2`） | unit 页 +0x00 / +0x04 / +0x700 / +0x710 / +0x900 / +0x904 |
| `AD0BE0`（`0xAD0BE0`） | `0x108FE00(idx,&val)`（idx==8 走错误路径） | unit 页 +0x04 |
| `AD0D30`→体 `0xAD0D90` | `0x108FEA0(idx,&blk)`（`0xAD0DD4`）、`0x108FF60(idx,&blk2)`（`0xAD0FC0`） | CE_STAT_PAS_TOP_Ctrl 命令块（pd_pixel/mode/pgain_mode/int_mode） |
| `AD2A10`（`0xAD2A10`） | `0x1090CE0(idx,en)`（`0xAD2A7C`）、`0x1090950(idx,en)`（`0xAD2AE0`） | unit 页 +0x400 / +0x600 窗口 |
| `AD1A60`（`0xAD1A60`） | `0x10905D0(idx,en)`（`0xAD1ACC`）、`0x1090460(idx,en)`（`0xAD1B8C`） | unit 页 +0x400 窗口 |
| `AD1ED0` / `AD2660` | 只打日志（`0x8DC`）+ 栈上拼参数块（后续经 driver 写） | — |

**CE MMIO（◆ 字面量 + 328 报告交叉）**：`0x108FD10/0x108FD50/0x108FE00/0x108FEA0/0x108FF60` 内
`ldr x1,[pool]` 的 pool 值 = **`0x16000000`**（file `0x108FD40` / `0x108FE98` 字面量）；
地址式 `x0 = (0x30+idx)<<12` ⇒ **unit 页基 = `0x16030000 + idx*0x1000`（idx=0..7）**，再 +0x00/+0x04/+0x400/+0x600/+0x700/+0x710/+0x900/+0x904。
⇒ **CE 配置是同步 MMIO 直写（不是命令环）**：只要 `AD0D30/AD1ED0/AD2A10/AD1A60` 执行，寄存器立刻被写；"生成了但没执行"只能在
`[0xD150000+0x20B4]` 域控制（bit14/15）被门住这一层，而不是"命令队列没被消费"。

---

## 三、关键字段表（谁写/谁读/为什么）

| 对象 | 偏移 | 写者（file） | 读者（file） | 语义 | 等级 |
|---|---|---|---|---|---|
| capture plan | `+0xC98/CA4/CB0/CBC` | 构建者 `0x89BFF4`（源 ctx+0x3C..3F） | Begin memcpy `0xD3B528` | 4 路 `pas[i].output_enable` = 1 | ◆ |
| 记录 `record`(0x22B8) | `+0x40`（对外指针位） | Begin 池分配（`0xD3B368` 起） | End `0xD40680`→param+0x40 | 记录基址（含 0xD20 plan 前缀） | ◆ |
| 记录 | `+0xC98..+0xCC8` | memcpy(plan,0xD20) | End `0xD40A1C`（4 次）、下传 StatPas 门 `0xCEEFE8` | pas 使能 | ◆ |
| 记录 | **`+0x1C68`（PAS 描述符）** | **app 内无填充者（◇/○）**；Begin 已 memset 0、只拷 0xD20 | End `0xD40760`（状态字 `+0x1C6C`）→param+0x90；分派器 `0xDCA490`→ctx+0x368；StatPas `0xCEF004` | 请求描述符：`+0` mode、`+4` 状态/计数、**`+0xC` senStripNum** | ◇ |
| `param`（ISP 请求） | `+0x40` / `+0x90` | End `0xD40680` / `0xD4076C` | 分派器 `0xDCA3AC` / `0xDCA48C` | record / PAS 描述符 | ◆ |
| stats_ctx | `+0x318` / `+0x368` | 分派器 `0xDCA3B0` / `0xDCA490` | StatPas `0xCEEFE4` / `0xCEF004` | 活跃 begin_in / PAS 描述符 | ◆ |
| CE TOP ctrl 入参 | `+0x00` pd_pixel=1、`+0x04` mode=1、`+0x08` pgain_mode、`+0x10` int_mode=2 | StatPas `0xCF0500/0xCF0528/0xCF052C/0xCF0568` | `AD0D30`→CE | **pd_pixel 硬编码 1**，与 60p 无关 | ◆ |
| CE unit 寄存器 | `0x16030000+idx*0x1000 + {0x00,0x04,0x400,0x600,0x700,0x710,0x900,0x904}` | CE 驱动 API（上表） | CE 硬件 | STAT 单元配置（含 PAS） | ◆ |
| `pas_info[].address_lsi` | — | **本链内 0 处写**（○） | — | PAS DMA 目标地址；候选 = `record+0x1C68` 内字段 或 RTOS 侧 | ○ |

---

## 四、对既有报告的勘误（本轮 ◆ 级）

1. **CE 驱动 API 地址全部漏了 `0x1000000` 位**：旧文（deep_ce_isp §3.1/§3.2、o4 §4.1-3、534 §一）写
   `0x8FD10/0x8FD50/0x8FE00/0x8FEA0/0x8FF60`；按 `bl` 立即数解码真值为
   **file `0x108FD10/0x108FD50/0x108FE00/0x108FEA0/0x108FF60`**（VA `0x1_1DAC5D10…`）。
   同理 AD2A10→`0x1090CE0/0x1090950`、AD1A60→`0x10905D0/0x1090460`、AD0D30→`0x108FEA0/0x108FF60`。
   **旧地址（0x8FD10 区）是另一段饱和算术库**，按旧地址反汇编会得到完全无关代码（本轮已复核）。
2. **534 §一 第 20 行"CE 串行化 `0x4A56E0` 区读 P+0xE64 → CE 命令"应删**：`0x4A5784` 是
   `mov w1,#0xe60; strh w1,[x19,#0xe6c]` 形态的 **debug 字段打包器**（deep_s9_submit §六 D8 ◆）。
3. **`0x0D150000` 不是 CE 主窗口**：CE 寄存器窗口（app VA）= **`0x16000000`**（analysis/328 §⑤ ◆ + 本文字面量）；
   `0x0D150000+0x20B4` 是 misc 域控制（`AD09C0` 的域/时钟握手），不要把它当 CE_STAT_PAS 数据寄存器。

---

## 五、`pas[i].output_enable` 到底被谁"转换"成 CE 配置（任务 1 答案）

**结论（◆）：没有函数把 pas 使能"复制/编码"进 CE 命令。**
- 全链里 pas 字节只有 **2 个读者**：
  ① End `0xD40A1C`：只用于"若=1 则要求 `param+0x90`（PAS 描述符）存在"；
  ② StatPas 入口 `0xCEEFE8/0xCEEFF4/0xCEF01C/0xCEF024`：只用于开闸（`0xC98==0`→ret，`0xCA4==0`→ret，`0xCB0/0xCBC==0`→只跑 2 路）。
- 闸后面的 CE 配置值**全部来自别处**：`[ctx+0x368]`（= `record+0x1C68`，PAS 描述符）+ 常量（pd_pixel=1/mode=1/int_mode=2）+
  全局 `[[0x1_178B95DC]]` + `[ctx+0xB]`/`[ctx+0x9DD]`。
- ⇒ **"pas=1 之后 CE 有没有被配置"的判定式**：
  `plan+0xC98=1` 且 `record 是活跃记录` 且 `record+0x1C68 有效` ⇒ StatPas 门通过 ⇒ CE 被配置；
  否则 CE 不配置。**请求层（pas=1）已经满足**，所以静态断点只能落在后两项。

---

## 六、断点判定（任务 3：可证伪的排序）

> 记 `A = [stats_ctx+0x318]`（活跃 begin_in）、`PAS = [stats_ctx+0x368]`（= 请求的 `param+0x90` = `record+0x1C68`）。
> 全部判据都要求 **录制中采样**（cave/hook 写洞），禁止事后读 DRAM（529 §31.2）。

| 序 | 断点 | 静态依据 | 判据（若成立会看到） | 若证伪则看到 |
|---|---|---|---|---|
| **B1（最可能）** | **`record+0x1C68` PAS 描述符块在 60p 下无效（`u32[+0x1C6C]==0`）或内容没跟上 v=3** ⇒ `param+0x90=NULL` 或 `PAS+0xC` 的 strip 数不可用 | Begin 把记录 memset 0 并只拷 plan 0xD20（◆）；`+0x1C68/+0x1C6C` 的 `movz` 全镜像 0 命中 ⇒ **app 内无填充者（◇/○）**，生产者必在 RTOS/ISP/CE | 60p 录制中 `PAS`（PA `0x4_17CDAA60 + ch*0xA18`）为 **0**（或 `record+0x1C6C`=0），而 30p 非 0；End `0xD40D8C`（line 0x21A 日志分支）命中 >0 | 60p `PAS` 非 0 ⇒ B1 否定 → B2；`PAS` 非 0 但 `PAS+0xC` 在 30p/60p 是 1 vs 3 ⇒ B1b（strip 几何差异） |
| **B2** | **活跃记录不是视频 plan**（`[ctx+0x318]` 指向 5 条 Begin↔End 路径之一的记录 ⇒ `+0xC98=0`）⇒ StatPas 入口 `0xCEEFEC` 直接 ret 0 | 8 个 Begin 提交点只有 `0x89C0E0` 调构建者（deep_record_fill §〇-4 ◆） | 入口 `0xCEEFE8` 处 `A+0xC98=0`（且 `A+0xB64=0` = 池记录族）；`0xCEEFEC` 分支计数命中 | `A+0xC98≥1`（模拟器 lens 态已是 1）⇒ B2 否定 |
| **B3** | **门通过但中间门拒绝**：`[ctx+0x3E8]/[ctx+0x468]/[ctx+0x900]` 为空、`[ctx+0x368]+0x114` busy、`[ctx+0xB]>2` 分支 ⇒ 在 CE 块（`0xCF04C0`）之前 return | 0xCEF134–0xCEF1B8、0xCEF02C（◆） | 入口计数 >0，但 `0xCF0350`（AD1ED0）与 `0xCF04D0/0xCF0570` 计数 = 0；返回码 ∈ {2,3} | `0xCF0570` 被调 ⇒ B3 否定 → B4 |
| **B4** | **CE 写发生了但 CE 不产数**（area/strip 与 v=3 不匹配，或 DMA 目标 `address_lsi` 未编程） | CE 访问器只写 mode/area，无地址；`pd_pixel` 恒 1（◆）；`address_lsi` 链内 0 写者（○） | CE MMIO 读回与写入一致（`0x16030000+idx*0x1000` 的 +0x00/+0x04/+0x700/+0x900），但 `ctx+8` 不增、`ctx+0xAEAC` 仍哨兵 | CE 寄存器被清零/回读不符 ⇒ 走 B5'（域控制）；`ctx+8` 增 ⇒ B4 否定 |
| **B5** | **CE 产数但回调/入环没有**（cross-component：`ctx+8` 写者、PAS 完成回调 `0x3796E4/0x379738`） | o4 §3.3：app 内无 `ctx+0xAEAC` 写者（◆ 编码级负证明） | `ctx+8` 录制中递增，但 `0x37DC50/0x38A620/0x37DDF4` 计数 = 0 | `ctx+8` 恒 0 ⇒ B5 否定（没产数） |

**排序理由（◇）**：30p 与 60p 走**同一条代码**（本报告 §七 S9/S5 同构 + 视频 plan 常量链）⇒ 差异只能来自
①`record` 内容（plan 由构建者填；但 pas 常量相同）②外部生产者给的 **`record+0x1C68` PAS 描述符**（策略/几何随模式变，尤其 v=1↔v=3）。
因此 **B1 是唯一"既在链上、又可能随 60p 变化、又在 app 内无写者"的环节**；B2 需要 60p 换了 Begin 提交路径（thunk LR 可一枪判定）；
B3/B4 都需要 B1/B2 先过关。

> **静态无法看到 `record+0x1C68` 的写者**：若六门要求"说不清为什么错就不许上机"，则上机前**必须**先用一轮纯只读采样回答 B1/B2（§八 清单 S1–S5），
> 该轮只读、不动任何字节，最容易过门。**任何盲写 `+0xC98`/CE 寄存器的方案都不要做**（denylist 精神 + DMA 写飞风险）。

---

## 七、S9 对照（任务 4，◆ 逐指令）

| 环节 | S5M2X V2.7 | S9 V2.1 | 证据 |
|---|---|---|---|
| 视频 plan 构建者 | `0x89BE60`（读 ctx+0x3C 起 4B 写 plan+0xC98..） | `0x8C4ED0`（同构；读 ctx+0x5C，结构版本 +0x20） | ◆ 前序 + 本轮抽查循环字节 `60f20291 / 22144038 / 02000039 / 1ffc0029 / 00300091 / 1f0003eb / 61ffff54` |
| eep bit13 → pas | `0x89F898`（`eor x1,x0,#0x2000; ubfx w1,w1,#0xD,#1`） | `0x8C944C` / `0x8D5714` | ◆ |
| BeginCapturingFrame | `0xD3B080`，记录 **0x22B8**，memset `0xD3B4EC`、memcpy `0xD3B528` | `0xD59F80`，记录 **0x22C8**（`0xD5A3F4 mov x2,#0x22c8`），memcpy `0xD5A430` | ◆ |
| 提交/End | `0xD3F920`：param+0x40←record `0xD40680`；**param+0x90←record+0x1C68（门=`[+0x1C6C]`）`0xD40758-0xD4076C`**；pas 遍历 `0xD40A1C`；投递 `0xD40A4C bl 0xFFD350` | **`0xD5EA90`：同序列 `0xD5F808`、`0xD5F8E0-0xD5F8F4`（`mov x9,#0x1c68; add; ldr w2,[x24,#0x1c6c]; cmp; csel; str x0,[x1,#0x90]` 逐条相同）、pas 遍历 `0xD5FBA4`、投递 `0xD5FBD4 bl 0xFF69B0`** | ◆ 本轮 |
| 统计分派查 `[param+0x40]→ctx+0x318` / `[+0x90]→ctx+0x368` | `0xDCA3AC/0xDCA3B0`、`0xDCA48C/0xDCA490`（函数 `0xDC9F00`） | 同字节序列在 **file `0xDA67F0`**（另一处 `0xDF4508`；函数入口未逐条确认 ○） | ◆ 站点 |
| `Isp_common_StatPas` | `0xCEEE80`；门 `0xCEEFE8`（`01607239`）、`0xCEEFF4`（+0xCA4）、`0xCEF004`（`[x25+0x368]`）/`0xCEF008`（`+0xC`=strip） | **`0xD0E3C0`**；门 **`0xD0E528`**（`01607239`）、`0xD0E530`（+0xCA4）、`0xD0E53C`（`[x24+0x368]`）/`0xD0E540`（`[x3+0xC]`） | ◆ 本轮 |
| 请求投递/接收 API | `0xFFD350`（post）/ `0xFFD8C0`（get） | `0xFF69B0`（post）/ 接收族地址未定位 ○ | ◇ |
| CE 访问器（AD1ED0/AD2660/AD09C0/AD0BE0/AD0D30/AD2A10/AD1A60） | 本报告 §2.5 | 未逐条比对（S9 同族字符串存在）○ | ○ |

**S9 60p 有 PD 的关键差异候选（◇，按可能性）**
1. **strip 数 v**：S9 60p = SDM24（h=1 **v=1**）；S5 h1v3 = SDM10（h=1 **v=3**）。`PAS+0xC`（senStripNum）在 S9=1、S5 h1v3 可能=3，
   StatPas 的 per-strip 循环与"2nd out"分支（`w21=(senStripNum==1)?0:!byte[ctx+0x9DD]`）直接受它影响；
   若 60p 的 PAS 描述符仍按 1 strip 生成/或 CE STAT 单元按 1 strip 配，则 3 strip 数据不产。
2. **谁生产 `record+0x1C68`**：若 S9 的该描述符由 ISP/RTOS 按模式正确生成、S5 h1v3 的模组未生成，则 B1 命中（app 代码同构 ⇒ 差异必在组件/数据侧）。
3. **视频请求 P 层差异（S9 `0x67DCD0` 写 `+0xC98=0x13`）与本链无关**：两机 begin_in 链的 pas 都来自 eep bit13（deep_record_fill ◆）；
   S9 的 `0x67DCD0` 写的是 sysconf 克隆块，不是本链记录。⇒ 不要再把"抄 S9 0x13"当修法。

---

## 八、下一步只读采样清单（任务 5；全部"录制中采样"，一轮全只读）

> 站点沿用已验证的 v3.17/v3.23 模式（hook 既有热调用点 + cave；cave 台账见 `port/ROADMAP.md`）。
> 推荐 hook **End 的 pas 循环入口 `0xD40A1C`** 或 **StatPas 入口 `0xCEEFE8`**（都在每帧统计上下文），一次采样回答 B1/B2；
> 若要区分 B3，再挂 `0xCF0350`（AD1ED0）/`0xCF0570`（AD0D30）计数。

| # | 语义 | PA | 宽 | 判读 |
|---|---|---|---|---|
| S1 | `[stats_ctx+0x318]`（活跃 begin_in） | **`0x4_17CDAA10 + ch*0xA18`**（= `0x1_17CDA6F8 + 0x318`） | u64 | 与记录池区比对，锚定实例 |
| S2 | `[[ctx+0x318]+0xC98]` / `+0xCA4` / `+0xCB0` / `+0xCBC` | 间接（cave 内 2 条 ldr） | u8×4 | 全 0 ⇒ **B2 命中**（入口 ret） |
| S3 | `[stats_ctx+0x368]`（PAS 描述符） | **`0x4_17CDAA60 + ch*0xA18`**（= `0x1_17CDA6F8 + 0x368`） | u64 | =0 ⇒ **B1 命中**（`param+0x90` 为 NULL） |
| S4 | `[S3+0xC]`（senStripNum）、`[S3+0x00/+0x04]` | 间接 | u32×3 | 30p=1 / 60p=3？ ⇒ B1b（几何差异） |
| S5 | End 的 `0xD40D8C`（"pas=1 但无 PAS 对象"日志分支）计数 | 计数器放洞 | u32 | >0 ⇒ B1 的另一直接证据 |
| S6 | `0xCF0350` / `0xCF04D0` / `0xCF0570` 计数 | 计数器放洞 | u32×3 | 入口>0 而全 0 ⇒ **B3**；`0xCF0570`>0 ⇒ CE 已下装 → 看 B4 |
| S7 | CE MMIO 读回：`0x16030000+idx*0x1000` 的 `+0x00/+0x04/+0x700/+0x900` | **低地址 MMIO（不是 0x4_ 前缀！）** | u32 | 与实际写入不符/被清 ⇒ B4/域控制 |
| S8 | `ctx+8`（PD 帧号）、`ctx+0xAEAC` 首 16B | `0x4_15C0C1E8` / `0x4_15C1708C` | u32 | 递增/离开哨兵 ⇒ CE 产数（B4 否定）；恒 0 ⇒ 不产数 |
| S9 | 正对照：同包 30p（eSM34/SDM1）跑一遍 | — | — | S2/S3/S4 与 60p 的差 = 断点直接证据 |

**门禁提示**：以上为纯只读采样设计，真机/模拟器执行前仍须按六门提交 `lumix_test_gate`（含 cave 台账、回滚=拔电池、单变量=一次只加一组采样）。

---

## 九、证据等级与未闭环

| 结论 | 等级 |
|---|---|
| plan pas=1 来源（eep bit13 取反，构建者 `0x89BE60` 指针算术写 `plan+0xC98..`） | ◆ |
| 提交链：`0xD3B080`(memset 0x22B8 + memcpy 0xD20) → `0xD3F920` 填 `param+0x40/+0x90` → `0xFFD350` 投递 → `0xFFD8C0` 取 → `0xDC9F00` 拷到 `ctx+0x318/+0x368` → `0xDD010C bl 0xCEEE80` | ◆ |
| `record+0x1C68`（状态字 `+0x1C6C`）是 PAS 描述符，`+0xC`=senStripNum | ◇（字段语义由 StatPas 用法 + End csel 门推出；结构头未命名） |
| `record+0x1C68` 在 app 内**没有填充者**（Begin 清零 + 只拷 0xD20；`movz 0x1C68/0x1C6C` 0 命中） | ◇/○（指针算术写者无法 100% 排除，但 memset 时序使"外部生产者"为最强解释） |
| StatPas 是 pas 使能的唯一"转成动作"点，且只作门；pd_pixel 恒 1 | ◆ |
| CE 驱动 API = file `0x108FD10/…`；CE MMIO = `0x16000000`，unit 页 `0x16030000+idx*0x1000` | ◆ |
| S5/S9 本链逐指令同构（含 `param+0x90←record+0x1C68` 序列与 StatPas 门） | ◆ |
| `address_lsi` 写者 / `record+0x1C68` 生产者 / S9 v=3 对应的 strip 行为 | ○ |
| 断点排序 B1>B2>B3>B4>B5 | ◇（逻辑自洽，待 §八 只读采样判定） |

**未闭环（按优先级）**：
1. `record+0x1C68` 块的**生产者**（RTOS/ISP/CE 侧）与它是否随 SDM v 变化——决定 B1/B1b；
2. 60p 录制期 `[ctx+0x318]+0xC98` 与 `[ctx+0x368]` 的真值（本文只能给静态）；
3. CE STAT 单元页寄存器语义（`0x16030000+idx*0x1000` 的 +0x400/+0x600/+0x700 窗口字段名）与 `address_lsi` 是否在其中；
4. S9 统计分派函数入口（`0xDA67F0` 站点所属函数）与 S9 接收 API 地址（本报告只给站点级）。

---

## 十、给 lead 的"下一步最小动作"

- **不要**再改 `P+0xE64` 或视频 builder（off-chain，且 pas 与模式无关）。
- **不要**直接写 `record+0x1C68`/`0xC98`/CE 寄存器（B1 未判定前属盲写）。
- **只做**：一轮 **60p vs 30p vs APS-C60p 的纯只读录制中采样**（§八 S2/S3/S4/S5），一枪判定 B1/B2；
  若 `PAS=[ctx+0x368]` 非 0 且 strip 数 30p/60p 不同 ⇒ 转 B1b（v=3 几何）并回 `deep_ce_isp §五 F2`。

---

## 十一、可复跑（本轮命令，全部只读）

```bash
source work/mac/env.sh; cd "$LUMIX_ROOT"
# 反汇编任意 file 区间（带 bl/b 目标换算成 file 偏移）
.venv-mac/bin/python /tmp/dc.py s5 0xD3F920 0x1E
.venv-mac/bin/python /tmp/dc.py s5 0x108FD10 0x40
# 全镜像 BL/B 交叉引用（找调用者）
.venv-mac/bin/python - <<'PY'
import sys; sys.path.insert(0,'work/s9port/open/deep_submit_art')
from xr import refs
for t in (0xDC9F00,0xCEEE80,0xD3B080,0xD3F920,0xAD0D30,0x108FD10,0xFFD350,0xFFD8C0):
    print(hex(t),[(hex(s),k) for s,k in refs('s5',t)][:8])
PY
# 字面量直读（CE MMIO 基址等）
.venv-mac/bin/python - <<'PY'
import sys; sys.path.insert(0,'/tmp')
from dc import d64
for o in (0x108FD40,0x108FE98,0xAD0BC0,0xCF2110): print(hex(o),hex(d64('s5',o)))
PY
```

**边界声明**：纯离线静态分析；未连相机/USB、未跑模拟器、未写任何字节、未调用 `lumix_test_gate`（无上机动作）。
文中所有"下装/采样/补点"均为离线设计单，上机前必须重新走六道门并过 denylist。

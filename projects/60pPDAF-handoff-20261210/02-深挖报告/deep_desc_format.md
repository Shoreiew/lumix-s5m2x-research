# DEEP-DESC-FORMAT · `record+0x1C68`（PAS 描述符）= `[ctx+0x368]` 消费者字段全解 / 最小合法描述符 / app 合成可行性 / S9 模板

> 子代理 `deep-desc-format`，2026-12-10 16:0x–17:0x（时间盒 55 min，**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）、
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1，VA 基址 `0x1_1C336000`）与既有报告/产物；
> **未连相机、未碰 USB、未跑模拟器，未写任何固件字节**）
> 换算：**file = VA − `0x1CA36000`（S9：− `0x1C336000`）**；PA = VA + `0x3_00000000`。
> 等级：**◆ 指令/字节直读可复核｜◇ 多源自洽强推断｜○ 未闭环**。
> 方法：capstone 5.0.7 对 `0xCEEE80` 全函数做**污点数据流扫描**（ctx→`+0x368`→desc，含 `add` 指针偏移传播），
> 再逐条人工复核；S9 用同法跑 `0xD0E3C0` 并逐窗口比对。

---

## 〇、一句话结论（给 lead）

1. **描述符格式已解出（◆）**：`[ctx+0x368]` 指向一个 **≥0x120 B** 的 PAS 请求块，StatPas 实际消费的字段集中在
   `+0x08`(u16)、`+0x0C`(u32 strip 数)、`+0x10..0x7F`(整块拷贝)、`+0x20+i*0x18`(4 条 strip 记录)、
   `+0x90+i*0x20`(4 条 pas_info：u64 DMA 地址 + 2×u32)、`+0x108`、`+0x114`(busy)、`+0x118..0x11B`(4 flag 字节)。
2. **最小"不崩"条件**：`+0x1C6C` 必须非 0（否则 End `0xD40768` csel 给 `param+0x90=NULL`），**且** 描述符 `+0x0C` 可读
   ——StatPas 在 **`0xCEF008 ldr w22,[x3,#0xC]` 先解引用、之后才到 `0xCEF138 cbz`** ⇒ **NULL 描述符会 data abort（VA 0xC）**，
   `+0x1C6C=0` + pas 门非 0 = 崩溃路径（历史"空指针风险"**成立**，不是被防御掉）。
3. **关键反证（◇）**：视频 plan 的 pas 门恒 1（`0x89BE60` 写 `plan+0xC98..=1`，◆）而相机录 60p 不崩 ⇒
   运行期 `record+0x1C68/+0x1C6C` 在正常录制里**必然已被（跨组件）填成合法非 NULL 描述符** ⇒
   **B1"60p 下描述符恒 NULL"与"不崩"矛盾**，B1 更可能是"内容/几何不对"（B1b）而非 NULL。
4. **app 合成可行但风险集中在 4 个字段**：`+0x0C`、`+0x20+i*0x18` 的使能/几何、`+0x90+i*0x20` 的
   **DMA 地址 address_lsi（必须 32 B 对齐、PA、指向真实 DRAM）**、`+0x114=0`。前者可由 begin_in/SDM 几何算出（◇），
   **address_lsi 在 app 内无现成"申请者"**（dump 族 `pas_info[]` 只有打印者，◆），给出 PA 的手段未闭环（○）⇒
   "合成合法描述符"可行但**"合成正确 DMA 地址"不可盲写**。
5. **S9 模板结论（◆）**：S9 `0xD0E3C0` 消费的字段**偏移/宽度/用法与 S5 完全一致**（含 `+0xC`、`+0x30..`、
   `+0x20/+0x38/+0x50/+0x68`、`+0x90+pair*0x20`、`+0x114`、`+0x118..0x11B`），S9 app 内同样 **0 处直接 `0x1C68` 偏移访问**
   ⇒ S9 只能做**格式模板**，其值同样来自跨组件生产者；S9 能 60p 有 PDAF 说明"生产者按模式生成正确描述符"这一层是可工作的。

---

## 一、消费者全景：从 Submit 到 StatPas（◆ 已有链复核 + 本轮补）

```
record 池成员（BeginCapturingFrame 0xD3B080：memset(record,0,0x22B8) + memcpy(record,plan,0xD20)，+0x1C68 在拷贝范围外）
  └─ 提交/End 0xD3F920
       0xD40758  mov x9,#0x1c68 ; add x0,record,x9
       0xD40760  ldr w2,[record,#0x1c6c] ; cmp ; csel x0,x0,xzr,ne
       0xD4076C  str x0,[param+0x90]          ; ★ NULL 门 = u32[+0x1C6C]
       （0xD40A1C 再遍历 record+0xC98.. pas 使能；0xD40A24/0xD40A28 若 pas=1 且 param+0x90=NULL → 仅打日志 line 0x21A 后继续）
  └─ 投递 0xFFD350 → 统计线程 0xDE70B0 → 取 0xFFD8C0 → 分派 0xDC9F00
       0xDCA48C/0xDCA490  [param+0x90] → [stats_ctx+0x368]   (= record+0x1C68)
  └─ 0xDD010C  bl Isp_common_StatPas (0xCEEE80)
       ctx = x25/x20 = stats_ctx（0x1_17CDA6F8 + ch*0xA18）
```

**入口处第一个解引用（◆，本轮校正）**：

```
0xCEEFE4  ldr  x0,[ctx+0x318]            ; begin_in
0xCEEFE8  ldrb w1,[x0,#0xC98] ; cbz -> ret   ; pas[0] 使能门
0xCEEFF4  ldrb w24,[x0,#0xCA4]; cbz -> ret   ; pas[1] 使能门
0xCEF004  ldr  x3,[ctx+0x368]            ; ★ 描述符
0xCEF008  ldr  w22,[x3,#0xC]             ; ★★ 无 NULL 检查的第一次解引用（NULL ⇒ VA 0xC data abort）
0xCEF00C  cmp  w22,#1 ; b.eq 0xCEF01C     ; =1 → 跳过读 [ctx+0x9DD]，w21=0
0xCEF01C/24 ldrb w1,[x0,#0xCB0]/[x0,#0xCBC] ; pas[2]/pas[3] 门（=0 只跑 2 路）
0xCEF02C  ldrb w4,[ctx+0xB] ; cmp #2 ; b.hi 0xCF09F0  ; 模式字节分支
0xCEF134  ldr  x20,[ctx+0x368] ; cbz x20,0xCEF984     ; ★ 防御性 NULL 分支（实际到不了：0xCEF008 已解引用）
0xCEF13C/44/4C  [ctx+0x3E8]/[ctx+0x468]/[ctx+0x900] 非空门
0xCEF158  ldr  w0,[x20,#0x114] ; cbnz -> ret 3        ; ★ busy 门
```

> ⇒ **两处 NULL 语义不同**：`param+0x90=NULL` 在 End 是"仅日志"；但一旦 begin_in 的 `+0xC98/CA4` 非 0，
> StatPas 会在 `0xCEF008` **真解引用 NULL**（data abort）。**任何"只把 plan pas 开 1、不填描述符"的补丁都会崩机。**
> 反过来，**现网 60p 录制不崩** ⇒ 描述符在运行时非 NULL ⇒ 跨组件生产者在工作（见 §五）。

---

## 二、`[ctx+0x368]` 逐字段读取表（◆ 指令级，S5 V2.7）

> "读点"给 S5 file；`desc` = `[ctx+0x368]` = `record+0x1C68`。"代理读"= 把 desc 内部指针交给 helper，由 helper 读。
> 全部读点由污点扫描 + 人工复核得到；`0xCEF9xx–0xCF1xxx` 的错误/日志分支里另有大量把 desc 指针当普通参数透传的点（不读内存），略。

### 2.1 直接读

| 偏移 | 宽度 | 读点（file） | 用途 / 判据 | 期望值 |
|---|---|---|---|---|
| `+0x08` | u16 | `0xCEFF4C`（单 strip 分支） | 写入命令块 `sp+0x278` 后 `bl 0xDC6E20`（请求/日志块打包器） | 小整数（unit/line id 类）◇ |
| `+0x0C` | u32 | `0xCEF008`；`0xCEF1E4` | **senStripNum**：①`==1` 时 S5 `b.eq 0xCEF01C` 只跳过 `[ctx+0x9DD]` 读（⇒ `enable_pas_2nd_out=0`），且在 `0xCEF858` 因 `[sp+0xd8]=(v==1)` 非 0 跳 `0xCEF97C`（`w26=7`）走单 strip 参数路径；S9 编译差异下 `==1` 跳 `0xD0E618` 跳过 CB0/CBC 门；②循环上界 `w26 = 2*v+3`（`+0x114==1` 时 `2*v+2`，`0xCEF860-0xCEF890`）；③全局缓存比较键（与 `[0x1_1D7280E0]+0xC` 比，不等则整块 0x120 memcpy） | v = 1..4；h1v3 下候选 3，S9 60p 候选 1 |
| `+0x10..+0x7F` | 0x70 B | `0xCEF260–0xCEF290`（7×ldp/stp） | **整块拷到栈** `sp+0x4A0..0x50F`，随后在 `0xCEF2B0` 起把 `+0x30/+0x34/+0x48/+0x4C/+0x60/+0x64/+0x78/+0x7C` 逐 8 B 拷到 `sp+0x1BC..0x1DB`（4 条 strip 记录的 8 B 头） | 与 §2.2 记录自洽的几何 |
| `+0x20` | u32 | `0xCEF7E8` | rec0 flag：`tbz #0` → 若 bit0 置 1 则 `[ctx+0x3E8]+0x10C += 1` | bit0 = strip0 有效（1） |
| `+0x38` | u32 | `0xCEF804` | rec1 flag → `[ctx+0x3E8]+0x114 += 1` | bit0 = strip1 有效 |
| `+0x50` | u32 | `0xCEF824`（`w19≠0` 才读） | rec2 flag → `[ctx+0x3E8]+0x11C += 1` | bit0 = strip2 有效 |
| `+0x68` | u32 | `0xCEF840` | rec3 flag → `[ctx+0x3E8]+0x124 += 1` | bit0 = strip3 有效 |
| `+0x90 + pair*0x20` | u64 | `0xCF035C`、`0xCF0438`、`0xCF0448`、`0xCF0428` | **pas_info[i].address_lsi**：①作为基址被加偏移（`0xCF0418 add x0,x2,w0,sxtw`）后写入 `AD2660` 参数块 `+0x10`（`sp+0x350`）；②对齐检查 `tst #0x1f`（**地址/尺寸须 32 B 对齐**） | PA（CE DMA 目标），32 B 对齐；来源 ○ |
| `+0x98 + pair*0x20` | u32 | `0xCF030C`、`0xCF0438/448` | **lineoffset_byte / 行偏移**：`w0 = w1<<1`（2nd-out 使能时）或 `w1`，比较后写 `sp+0x568`；`address += 该值`（`0xCF0374`） | 行字节数类，偶数/对齐 |
| `+0xA0 + pair*0x20` | u32 | `0xCF02D0` | **size_pix / 宽度限**：`w10 = w3>>1`（2nd-out 生效时）或 `w3`，与 begin_in 侧值比较取小写 `sp+0x52E` | 宽度/尺寸类 |
| `+0x108` | u32 | `0xCF0218` | `cset w0, ne` → 参数 `sp+0x558`（单 strip 分支的使能/标志） | 0/1 类 |
| `+0x114` | u32 | `0xCEF158`（→ ret 3）、`0xCEF888`（cmp #1）、`0xCF001C`、`0xCF0288`（逐 strip：`==1` 且奇位时跳过该 strip）、`0xCF04EC`（cmp #1/#2 错误分支） | **busy/status**：入口非 0 立即返回 3（不配 CE）；==1 改变循环上界/逐 strip 跳过；==2 走错误处理 | **必须 0**（正常路径） |
| `+0x118` | u8 | `0xCF050C`（pgain）、`0xCEF8CC`（拷入命令块） | `pastop_ctrl.pgain_mode = !byte[desc+0x118]`；并作为 4 flag 字节第 0 个拷进 `sp+0x245..` 命令块 | 0 ⇒ pgain_mode=1（老路径） |
| `+0x119` | u8 | `0xCEF8D4` | 拷入命令块（flag1） | 0/1 类 |
| `+0x11A` | u8 | `0xCEF8DC`、`0xCF058C` | ①拷入命令块（flag2）；②`if !=0` 才 `bl AD1A60`（CE STAT PAS init/收尾） | 0 可省 AD1A60；1 则额外下装 |
| `+0x11B` | u8 | `0xCEF8E4` | 拷入命令块（flag3） | 0/1 类 |
| `+0x00..+0x11F`（整段） | 0x120 B | `0xCEF1F4`（`mov x2,#0x120; bl memcpy(global[0x1_1D7280E0], desc, 0x120)`） | 若 `[ctx+0x7FC]!=0` 且 `desc+0xC != global+0xC` 则把 **0x120 B 全块**快照到全局缓存；后续消费者（未定位 ○）读的是该缓存 | 整块须可安全整段读（≥0x120 B） |

> 注：污点扫描在错误/日志分支报出的 `0xCF0E9C` 之后若干"读"多为**同一寄存器别名在不同路径上的过近似**，
> 已人工排除（不属于正常吞吐路径）。

### 2.2 代理读（desc 内部指针交给 helper）

| 调用 | helper（S5 file） | 传入的 desc 指针 | helper 实际读 | 语义（◇） |
|---|---|---|---|---|
| `0xCEF054`、`0xCEF124` | `0xCEC550` | `+0x30,+0x34,+0x48,+0x4C`（rec0/rec1 的 `+0x10/+0x14`） | `[+0x30] [+0x34] [+0x48] [+0x4C]` u32（helper 内 `0xCEC55C/588/5A8/5C4/624/684`） | 输入重叠区/输出区计算（候选 `isp_common_CalcPasInOverlapAndOutArea`），输出 u16 到 `sp+0x10C/10E` |
| `0xCEF080` | `0xCEC550` | `+0x60,+0x64,+0x78,+0x7C`（rec2/rec3） | 同上 | 第 2 路 |
| `0xCEF188` | `0xCEE6C0` | `x2=+0x20, x3=+0x40, x4=+0x44` | rec0 `+8/+0xC/+0x10/+0x14`、rec1 `+8/+0xC`（`0xCEE6EC/6F4/708/71C/728/734`） | 输出区/重叠区二次计算（候选 `SetPasSpt`） |
| `0xCEF1B8` | `0xCEE6C0` | `x2=+0x50, x3=+0x70, x4=+0x74` | rec2 `+8/+0xC/+0x10/+0x14`、rec3 `+8/+0xC` | 第 2 路 |
| `0xCEF584` | `0xCEC200` | `x3=desc+0x30`（`0xCEF518-0x520` 经栈参数） | strip 记录/面积参与计算 | 输出区/裁剪计算 |
| `0xCEF9D8` | `0xDC6E20` | 命令块内含 desc 指针（非解引用） | — | 请求/日志块打包（含 `+0x08`） |

### 2.3 描述符布局（◇，由 §2.1/2.2 反推）

```
desc+0x00  u32?  (0x00..0x07 未被 StatPas 直读；整块进 0x120 缓存)
desc+0x08  u16   unit/line id（命令块用；非门）
desc+0x0C  u32   senStripNum  ★核心
desc+0x10  ---- 0x10..0x7F: 整块拷栈 -------------------------------------------------
desc+0x20  rec0 { +0x00 u32 flag(bit0=strip0 enable) ★；+0x08 u32；+0x0C u32；+0x10 u32；+0x14 u32 }
desc+0x38  rec1  同上（stride 0x18）
desc+0x50  rec2
desc+0x68  rec3
desc+0x80  ---- 0x80..0x8F 未见 StatPas 直读（只随 0x120 缓存走）-------------------
desc+0x90  pas_info[0] { +0x00 u64 address_lsi ★(32B 对齐)；+0x08 u32 lineoffset/size；+0x10 u32 size/width }
desc+0xB0  pas_info[1]（stride 0x20）
desc+0xD0  pas_info[2]
desc+0xF0  pas_info[3]
desc+0x108 u32   使能/标志（单 strip 分支；cset 后进参数）
desc+0x10C ~     （未直读，随缓存）
desc+0x114 u32   busy/status ★必须 0
desc+0x118 u8    pgain 源（0→pgain_mode=1）
desc+0x119 u8    flag1
desc+0x11A u8    AD1A60 门（≠0 才调）
desc+0x11B u8    flag3
desc+0x120 整块缓存快照上界（实际结构可能更长；StatPas 读到 +0x11B）
```

---

## 三、字段 → CE 配置动作映射（◆ 调用点 / ◇ 语义）

```
desc+0x0C (v) ──► per-strip 循环上界 w26=2v+3（0xCEF860–0xCEF890）
                 └► 每轮：BL AD1ED0(idx,&sp+0x510)（0xCF0350）── CE_STAT_PAS 每路 "Start_Write"/area（CE 窗口 0x16000000）
                          BL AD2660(idx,&sp+0x340)（0xCF0384）── 第二组参数（面积/几何）
desc+0x90+i*0x20.address_lsi ──► AD2660 参数块 +0x10（sp+0x340+0x10=0xCF0350 写入 [sp+0x350]）
                 └► AD2660 内 0xAD2758 ldr x2,[params+0x10] ; 0xAD2764 bl 0x1CA36ADC → 低层 CE 驱动/CAM 命令
                    ⇒ **address_lsi 是唯一真正"喂给硬件 DMA 目标"的描述符字段**
desc+0x20+i*0x18.flag.bit0 ──► [ctx+0x3E8]+0x10C/0x114/0x11C/0x124 计数（使能累积，供上层判 PAS 输出有效）
desc+0x114 ──► 入口 cbnz → 返回 3（CE 一个寄存器都不碰）；==1 时过滤奇数 strip；==2 走错误分支
desc+0x118 ──► AD0D30 `CE_STAT_PAS_TOP_Ctrl`: pastop_ctrl.pgain_mode = !(+0x118)（0xCF050C-0xCF052C）
desc+0x11A ──► if !=0: BL AD1A60（CE STAT PAS init/收尾）
desc+0x08  ──► 命令/日志块（0xDC6E20）
整块 0x120 ──► 全局缓存 [0x1_1D7280E0]（另一消费者 ○；说明描述符是"跨请求共享的配置快照"）
常量（与描述符无关，硬编码）：pd_pixel=1、mode=1、int_mode=2、+0x0C=(global==0?2:0)（0xCF0500–0xCF0568）
```

---

## 四、最小合法描述符（分三级）

### L0 · "不崩"（仅避免 NULL 解引用）◆
- `record+0x1C6C` 非 0（End 才把 `param+0x90` 指向 `record+0x1C68`）；
- `record+0x1C68` 指向的块 ≥ 0x120 B **全 0 也可以**（`+0xC=0` 不崩，只是后续行为退化），**但块本身不能是 NULL 指针值**。
- 注：若 `+0x1C6C=0` **且** begin_in 的 `+0xC98/CA4` 非 0 → `0xCEF008` data abort（**危险**）。

### L1 · "过门到 CE 配置块"（◇，本报告推断）
- `+0xC` = 1..4（否则循环上界/单 strip 分支异常）；
- `+0x114` = 0（busy 门）；
- `+0x20+i*0x18` 的 `+0x00` bit0 对有效 strip 置 1（否则该 strip 的 PAS 输出计数不进 `ctx+0x3E8`）；
- `+0x118..0x11B` = 0 最省事（pgain_mode=1、跳过 AD1A60）；
- `+0x108` = 0/1（单 strip 分支参数；建议 0）。

### L2 · "功能正确"（◇，需要真实值）
- `+0x0C` = 实际 SDM strip 数（h1v3 候选 3，30p 候选 1；S9 60p 候选 1）；
- `+0x90+i*0x20`：`address_lsi` = **PA、32 B 对齐、可被 CE DMA 写的 DRAM 缓冲**；
  `+0x98` = lineoffset/行字节（偶数），`+0xA0` = 宽度/尺寸（偶数，若 2nd-out 路径则代码取其半）；
- 4 条 strip 记录的 `+8/+0xC/+0x10/+0x14` 与 `+0x10..0x7F` 块内几何**自洽**（来源候选：begin_in 的
  `calc_in+0xE60..0xEF4` 输出描述符区，由唯一填充器 `0x7AD010` 写，◆ 填充点/◇ 字段语义；以及 SDM/TG 几何表）。

> 零描述符（L0）能过 NULL 门，但 `+0xC=0` / 使能 0 ⇒ per-strip 循环不产有效配置、`ctx+0x3E8` 计数不进、CE 收到的 area/address 全 0
> ⇒ **不会产 PDAF 数据**（等于"没配"）。

---

## 五、app 侧合成可行性评估（核心）

### 5.1 先验反证：运行期描述符必然非 NULL（◇ 强）

- 视频 plan 的 pas 门 = 恒 1（`0x89BE60` 由 eep bit13 取反写 `plan+0xC98..`，◆；`deep_ce_command §2.1`）；
- 若 `record+0x1C68/+0x1C6C` 真为 0，则 End 给 `param+0x90=NULL`，StatPas 到 `0xCEF008` 解引用 NULL → 内核 data abort；
- **实测 60p/30p 录制都不崩机**（历史记录无此 panic）⇒ 运行期该块**已由生产者填成非 NULL 合法描述符**。
⇒ 之前"B1 = 60p 描述符为 NULL"的形态**基本可以排除**；60p 差异更可能是 **B1b：v=1↔v=3 的 `+0xC`/几何/地址与 CE 期望不匹配**
  （S5 h1v3 SDM10 v=3 vs S9 SDM24 v=1），或生产者按旧几何填了 v 不匹配的值。

### 5.2 可合成性逐字段（○/◇）

| 字段 | app 内可算？ | 值来源候选 | 风险 |
|---|---|---|---|
| `+0x0C` strip 数 | ◇ 可 | SDM 配置/SDM v（mode7 七件套数据）、begin_in 对应几何 | 填错 = CE 路数错 |
| `+0x20..+0x7F` 几何/使能 | ◇ 可 | `[ctx+0x318]+0xC94..`（开始/结束/面积，由 `0x7AD010` 填）与 SDM/TG 几何；`+0x10..+0x7F` 整块可整段拷自 begin_in 同类块 | 需与 CE 的 area 语义对齐（未闭环） |
| `+0x108`/`+0x118..+0x11B` | ◆ 可 | 常量 0（最省）；`+0x118` 取 0 保 pgain_mode=1 | 低 |
| `+0x114` busy | ◆ 可 | 写 0；但运行期该字由生产者维护，per-frame 覆盖有竞争 | 低 |
| `+0x90..+0x11F` **address_lsi** | **○ 不可盲算** | 候选 a：4 个 DRAM 全局缓冲指针 literal（`0x1_0FAB2970/2928/2918/2908/2910/2BE8`，◆ literal）；候选 b：PD 目标 `ctx+0xAEAC` 所在缓冲；候选 c：生产者已给（最可能） | **最高**：错地址 = CE DMA 写飞 DRAM（无恢复风险） |

### 5.3 合成钩子最小方案（若坚持 app 合成）

- **写入点（推荐）**：`0xD3F920` 提交/End 内、`0xD4076C str x0,[param+0x90]` **之后**插跳板：先 `mov x9,#1; str w9,[record+0x1C6C]`，再按 L1/L2 填 `record+0x1C68` 块（或把事先算好的模板整块 `memcpy(record+0x1C68, template, 0x120)`）；
  - 备选：`0xD3B080` Begin 的 `memcpy(record,plan,0xD20)` 之后（`0xD3B528` 附近）——但要注意每帧都重建，必须每帧写（◆ memset+memcpy 时序）。
- **写什么**：L1 字段 + 从 begin_in 复制的几何 + （如果拿得到）**上一次由生产者填好的同模式块**（运行期先采样一次 → 作为模板回填，属于"值来源外置"的折中）。
- **风险**：① DMA 地址（见 5.2，**禁止盲写**）；② cache 一致性（CE 读 DRAM，app 写需 clean，参考 536 §六"devmem3 写 + 无 cache 维护无效"教训）；③ `+0x114` busy 竞争（生产者可能同时在写）；④ 只对"提交/End 路径"生效，若 60p 走另一 Begin 路径（8 条中）则漏。
- **判据先于写**：先做 `S3/S4` 只读采样（`[stats_ctx+0x368]`、`[+0x0C]`、`[+0x00/+0x04]`、`+0x90` 地址值）——
  拿到 30p/60p 两份**真实描述符内容**后，才有资格谈"合成值是否正确"。

---

## 六、S9 对照（◆ 逐窗口）

| 环节 | S5 V2.7 | S9 V2.1 | 证据 |
|---|---|---|---|
| StatPas 入口 | `0xCEEE80` | `0xD0E3C0`（同 `sub sp,#0x600` 形态；ctx=x24） | ◆ |
| 入口门 | `0xCEEFE8/0xCEEFF4`（+0xC98/+0xCA4） | `0xD0E524/528/530`（+0x318/+0xC98/+0xCA4） | ◆ |
| **desc 解引用** | `0xCEF004 ldr x3,[ctx+0x368]`；`0xCEF008 ldr w22,[x3,#0xC]` | `0xD0E53C ldr x3,[x24,#0x368]`；`0xD0E540 ldr w21,[x3,#0xC]`，`0xD0E544 subs #1; b.eq 0xD0E618`（v==1 跳过 CB0/CBC 门） | ◆ 同读法 |
| helper 调用（代理读） | `0xCEC550`×2：`+0x30/+0x34/+0x48/+0x4C`、`+0x60/+0x64/+0x78/+0x7C` | `0xD0AA90`×2：**同偏移**（`0xD0E56C-0x584`、`0xD0E5A0-0x5B4`） | ◆ |
| 输出区二次计算 | `0xCEE6C0`×2 | `0xD0CC00`×2（同 `+0x20/+0x40/+0x44`、`+0x50/+0x70/+0x74`） | ◆ |
| `+0x114` | `0xCEF158`、`0xCEF888`、`0xCF0288` | `0xD0E6E4`、`0xD0EE3C`、`0xD0F868` | ◆ |
| rec flag `+0x20/+0x38/+0x50/+0x68` | `0xCEF7E8/804/824/840` | `0xD0EDA4/EDC0/EDE0/EDFC`（同 `tbz #0`） | ◆ |
| `+0x118..+0x11B` | `0xCEF8CC–0xCEF8E4` | `0xD0EE80–0xEE98` | ◆ |
| `+0x108` | `0xCF0218` | `0xD0F7DC` | ◆ |
| per-strip `+0x90+pair*0x20`（u64 地址/+0x98/+0xA0） | `0xCF035C/0428/0438/0448`、`0xCF030C`、`0xCF02D0` | `0xD0F940/944/9BC/9C8/9D0`、`0xD0F8F0`、`0xD0F8AC` | ◆ 同指令形态（`add x3,x28,x2,lsl #5`） |
| `+0x08` u16 | `0xCEFF4C` | `0xD0F504` | ◆ |
| app 内 `0x1C68` 直接偏移访问 | **0 命中**（全指令流 mem 偏移扫描 + u64 常量 0 命中） | **0 命中**（同法） | ◆ |

> **模板结论**：S9 的描述符**字段偏移/宽度/语义与 S5 完全同构**，可当"格式模板"（含哪些字段必须填、宽度、对齐要求）；
> 但 **S9 app 也没有 `record+0x1C68` 写者** ⇒ 值同样来自跨组件生产者 ⇒ **S9 不能提供"值模板"**（除非能 dump S9 运行期真值，需另立项）。
> S9 60p 有 PDAF + 消费端同构 ⇒ "生产者按模式正确生成描述符"这条路在 S9 上是通的，S5 h1v3 的差异最可能在**生产者数据/模式输入**（v=3）。

---

## 七、未闭环（按优先级）

1. **描述符生产者身份与写入时机**（RTOS/ISP/CE DMA？）：app 内 0 处偏移访问（◆），但"指针算术写者"未 100% 排除（○）；
   建议按"记录缓冲 PA → RTOS 共享内存写者"或"0xFFD350 请求结构内嵌描述符回填"两条线查。
2. **运行期真值**：`[stats_ctx+0x368]`、`+0xC`、`+0x90..` 地址的 30p vs 60p 双采样（只读）——决定 B1b 是否成立。
3. `+0x114` 的 0/1/2 语义（busy？错误码？）与"谁清它"。
4. `+0x00..0x07`、`+0x80..0x8F`、`+0x10C..0x113`、`+0x11C..` 的消费者：0x120 全局缓存的下游函数未定位。
5. `address_lsi` 的合法缓冲区/PA 换算路径（app 内如何拿到 PA）——**决定 app 合成是否可能**。
6. 2nd-out 路径（`w21=!byte[ctx+0x9DD]`、`w28` 标志）与 `AD1A60` 的实际 CE 动作。

## 八、证据等级汇总

| 结论 | 等级 |
|---|---|
| `[ctx+0x368]` = `record+0x1C68`（经 `param+0x90`，End 门 = `u32[+0x1C6C]`） | ◆（沿用 534/536 且本轮复核对齐） |
| StatPas 在 `0xCEF008` 无 NULL 检查解引用 `desc+0xC`；NULL ⇒ data abort | ◆ |
| 字段表（§2.1/2.2：+0x08/+0x0C/+0x20../+0x90../+0x108/+0x114/+0x118..11B 及各 helper 代理读） | ◆ 读点/宽度；◇ 语义/期望值 |
| 描述符布局（§2.3，含 pas_info[4] stride 0x20、strip rec[4] stride 0x18） | ◇ 强推断（多源一致） |
| `address_lsi` 经 `AD2660→0x1CA36ADC` 喂硬件（32 B 对齐要求） | ◆ 调用/指令；◇ "DMA 地址"语义 |
| 运行期描述符非 NULL（否则录制会崩） | ◇ 强 |
| 最小合法描述符 L0/L1/L2 | ◇（L0 中 NULL 判断为 ◆） |
| app 合成：几何/flag 可算，address_lsi 不可盲写 | ◇/○ |
| S9 消费端逐字段同构、S9 app 无 1C68 写者 | ◆ |
| 生产者身份、运行期值、CE area 语义 | ○ |

---

## 附：可复跑

- 污点扫描：`/tmp/desc_scan2.py`（S5）、`/tmp/s9scan.py`（S9）——逻辑：ctx→`+0x368`→desc，`add` 传播偏移，报 `ld*`/`st*`/`bl` 的 desc 根指针参数。
- 指令流偏移扫描：`/tmp/off_scan.py`（S5 0x1C00..0x1D20 mem 偏移 + u64 常量 0x1C68）。
- 既有反汇编：`work/s9port/open/deep_art/statpas_full.txt`（注意：**只覆盖到 file 0xCF1ECC**，0xCF1ECC 之后需重反汇编；
  `0xCF2584` 一类目标地址可直接用 capstone 按 file 起始反汇编）。
- 关键代码窗口：`0xCEF004–0xCEF200`（入口+helper）、`0xCEF254–0xCEF2D8`（整块拷贝）、`0xCEF7E4–0xCEF8F8`（rec flag/flag 字节）、
  `0xCF0258–0xCF045C`（per-strip 循环/pas_info）、`0xCF04C0–0xCF05B0`（CE TOP ctrl 块）。
- S9 对应窗口：`0xD0E53C–0xD0E744`、`0xD0E7F0–0xD0E858`、`0xD0EDA4–0xD0EE98`、`0xD0F85C–0xD0FA40`。

> ⚠ **勘误（2026-12-10 17:0x，见 analysis/538-结论审计）**：本文"app 内无 `+0x1C68/+0x1C6C` 写者"结论**错误**。
> 写者存在于 file `0xD4BB90`：`0xD4BCC4 mov x0,#0x1c68`（LE `008d83d2`）+ `0xD4BCCC bl 0x1CA370A4(memcpy)`，
> 由 `mov imm + add + memcpy` 构成，位移/字面量池扫描会漏掉。RTOS 侧无写者的结论仍成立（镜像 0 命中）。

# deep-rtos-descriptor · `record+0x1C68/+0x1C6C`（PAS 描述符/门）生产者定位：RTOS program#0 与 S9 对照

> 子代理 `deep-rtos-descriptor`，2026-12-10 16:0x–17:0x（时间盒 60 min），**纯离线**：只读
> `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基 `0x1_1CA36000`）、
> `rtos_x27.bin`（= program#0，1,726,976 B，SHA-256 `d5560d15…d843d7`，VA 基 `0x1_0F926000`）、
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1 / MC8259，36,127,440 B，VA 基 `0x1_1C336000`）、
> `work/s9unpack/program_sub/00_rtos.bin`（S9 program#0，1,839,104 B，VA 基 `0x1_0F926000`）
> 与既有报告。**未连相机、未碰 USB、未写任何字节** ⇒ 无上机动作，不涉 `lumix_test_gate`。
> 换算：**app file = VA − 图像基址；PA = VA + `0x3_00000000`**；RTOS file = VA − `0x1_0F926000`。
> 工具：capstone 5.0.7（`.venv-mac`），`skipdata=True` 全镜像线性反汇编。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 一句话：**RTOS program#0 不是写者（编码级穷尽否定）；S9 的 program#0 同样不是；写者若有，只在 compress_pr 自己的 per-capture-type 提交族里**。

---

## 〇、结论先行（8 条）

1. **RTOS program#0 = 编码级否定（◆）**：S5 `rtos_x27.bin` 全镜像反汇编 431,744 条（skipdata 74,721 条数据）：
   - 立即数/访存位移 = `0x1C68`/`0x1C6C` 的指令 **0 条**；
   - 原始 u32/u64 字面量 `0x1C68`/`0x1C6C` **0 处**；
   - 对 5 个 record 池 VA（`0x1_17B5E848/0x1_17B67338/0x1_17B6DB68/0x1_17B74398/0x1_17B62DC0`）与统计 ctx `0x1_17CDA6F8` 的 u64 引用 **各 0**；
   - **整个 record 池所在页区 `0x1_17B5E000–0x1_17B80000` 的 u64 引用 = 0**（而 program#0 在同级 BSS 区 `0x1_17xxxxxx` 共 2,085 处引用，不是"扫不到"）；
   - 字符串 `StatPas/pas_info/pd_pixel/sdc_pdaf` **各 0**。
   ⇒ **改 RTOS 无最小补丁点：program#0 连 record 地址都不静态引用，也没有该字段的偏移常量。**
2. **S9 program#0 同构否定（◆）**：S9 `00_rtos.bin` 459,776 条指令同样 0 命中；对 S9 自己 **7 个 record 池**
   （`0x1_17B...`：`0x117756BE8/0x117758768/0x117819DA0/0x11781E338/0x1178228D0/0x117829130/0x11782F990`，
   各 17 处字面量，见 §五）与 S9 统计 ctx `0x1_17AF4AC0` 的 u64 引用 **全部 0**。
3. **app（compress_pr）同样无写者——否定强度升级（◆）**：全镜像扫描**访存位移** `0x1C68` 共 12 处、`0x1C6C` 共 12 处，
   除 End 的 2 处 `ldr w2,[x24,#0x1c6c]`（`0xD40760`/`0xD40960`）外，**没有一处带 record 语义**（无池地址、无 0x22B8 stride、无"块首+门"配对），
   而是两类**寄存器窗口/其它结构体**：
   - `VA 0x1_0F810000 + 0x14000` 系的 ISP/SDC 寄存器块：站点 `0x4F9D60–0x4F9FE8`（strh/ldrh `+0x1c60..+0x1c72` 曲线/系数群）、
     `0x37ACA0–0x37AD0C`（16-bit LUT 线性插值，读 `+0x1c62/+0x1c64/+0x1c66/+0x1c68/+0x1c6a`）；
   - `0x16480000 + idx×0x4000`（DISP 系 PA/恒等 MMIO）：站点 `0x1068D20`（11-bit 值写 `+0x1C68`）、`0x1069000`（三个 10-bit 字段打包写 `+0x1C6C`，非法参数返回 `0x6000001`）；
   - 其余零散命中（`0xB89790/0xB897D4` 浮点写到另一结构体、`0xE6B028/0xE72BF4/0x1054E00` 等）同样不是 record 访问。
   之前的"`movz #0x1C68/#0x1C6C` 0 命中"只覆盖了寄存器物化形式；本轮把 **LDR/STR 位移形式与字面量池**也扫尽 ⇒ 仍无 record 写者。
   S9 app 同扫（9,031,860 条）：67 处命中，**结构与 S5 同类**——2 处 = S9 End 读（`0xD5F8E8/0xD5FAE8`），其余为上述寄存器/结构体族
   （`0x534350…/0x5719E0…/0x106590C/0x1065C30` 等），无 record 语义 ⇒ **S9 app 也没有 record 写者（◆）**。
4. **"S9 有 60p PD ⇒ S9 一定填这个门"不成立（◆ 否定 + ◇ 反推）**：S5/S9 的 End 序列逐条相同、app/RTOS 双侧否定相同。
   若 S9 60p 真的走 StatPas 且门为 0，则 `[ctx+0x368]=NULL` 会在 `0xCEEFE4/0xCEF004` 之后**空指针解引用**；
   S9 能稳定跑 60p ⇒ 要么门非 0（写者以运行期数据/其它组件形式存在，静态未捕获），**要么 S9 60p 的 PD 不走这条 record 链**。
   静态证据只支持后者/未知；不能拿"S9 有"当作 S5 侧写者存在的证据。
5. **结构性必然性（◇）**：`Isp_common_StatPas 0xCEEE80` 先读 `[ctx+0x318]+0xC98/CA4/CB0/CBC`，通过后**立即**
   `ldr w22,[x3,#0xC]`（`x3=[ctx+0x368]`，`0xCEF004/8`）且全程**无 NULL 检查** ⇒ 任何"PAS 统计真正执行"的模式
   （30p/APS-C 有 PD：`0x388100` 439–484 次）其 `record+0x1C6C` **必须非 0**。
   ⇒ 60p 的 5,043 次采样恒 0 只证明 **60p 视频提交路径没跑到该写者**，不能推"写者不存在/必须 RTOS 填"。
   写者 = 与 capture type/模式绑定的一条 **compress_pr 内路径**（◇）。
6. **PAS 描述符块格式（◆ 偏移，◇ 语义）**：`record+0x1C68` 起 **0x120 B**（由 End 的下一个门 `+0x1D8C` 定界）：
   `0x30 B 头 + 至多 5 个 0x30 B strip 项`；StatPas 读 `+0xC`=senStripNum、strip0=`+0x30/+0x34/+0x48/+0x4C`、
   strip1=`+0x60/+0x64/+0x78/+0x7C`（步进 0x30）、后续门 `+0x114/+0x118/+0x11A`。
   record 其余"带门子块"见 §二（`+0xD20/+0x1020/…/+0x2060`，门均在块 `+4`），尾部 `0x2130–0x21B0` 为 16×u64 缓冲指针。
7. **交互链（◆ 代码直读 + ◇ 结论）**：Begin `0xD3B080` 先 `memset(record,0,0x22B8)`（`0xD3B4EC/0xD3B518`）、
   再 `memcpy(record,plan,0xD20)`（`0xD3B51C/0xD3B528`）⇒ **每个 capture 周期尾部清零，写者只能落在 Begin→End 窗口内**。
   End `0xD3F920` 只读门并打包 `param+0x90`；消费者链（投递 `0xFFD350`→统计线程 `0xDE70B0`→分派器 `0xDC9F00`→StatPas `0xCEEE80`）
   **全部在 compress_pr 内**，program#0 不含 `param`/record 结构知识（◆ 否定）⇒ "RTOS 通过 IPC 回填"无静态证据；
   若 RTOS 要写，必须先把 record 指针从 Begin 链经 syscall/IPC 传出，本轮未在 Begin 的调用序列（`0xFFE9F0/0xD1C4C0/0xD0B010/0xCF9E90…`）
   找到这种传出（○ 未逐链闭合）。
8. **可行性结论**：**既不是"app 无写者、只能改 RTOS"，也不是"改 1 字节"**。
   - 改 RTOS：无目标（◆ 否定），不建议。
   - 只强开 record pas（E1/E2）而不提供描述符 ⇒ StatPas **空指针/重启风险**（◆）。
   - 正确下一步 = ①静态：把 **14 个 per-type End 族**（§四）里的尾部构建者读出来；②运行期只读：**30p/APS-C** 采 `record+0x1C68/+0x1C6C`（60p 已证 0；非 0 即写者存在且模式相关）。
   - 若最终写者只服务 still/其它 type，app-only 最小补丁点 = End `0xD40768 csel` 改指向 compress_pr BSS 内预置的 **0x120 B 静态描述符模板**（需先闭合 `+0x30` area 与 `+0x114 busy` 语义、以及 `address_lsi` 来源；风险高）。

---

## 一、RTOS program#0 穷尽否定（◆，本轮新增，任务第 1 项）

### 1.1 扫描口径与结果

| 项 | S5 `rtos_x27.bin` | S9 `00_rtos.bin` |
|---|---|---|
| 大小 / SHA-256 | 1,726,976 B / `d5560d15…d843d7` | 1,839,104 B / `bd4840eb…d0ffab` |
| VA 基（=PA−0x3_00000000） | `0x1_0F926000` | `0x1_0F926000` |
| capstone 线性反汇编 | **431,744** 条（skipdata 74,721） | **459,776** 条（skipdata 80,508） |
| 立即数/位移 == `0x1C68` 或 `0x1C6C` | **0** | **0** |
| 邻近带（`0x1C00–0x1D00`）出现 | 26（全为 `mov w,#0x1c40/0x1c30/0x1c60/0x1c20/0x1c90`、`ldr/str h [x,#0x1cbc/0x1cbe]`、udf 数据） | 24（同位近似） |
| 原始 u32/u64 `0x1C68`、`0x1C6C` | **0 / 0** | **0 / 0** |
| 5 个 record 池 VA 的 u64 引用 | **各 0** | S9 自己的 7 池 **各 0** |
| 统计 ctx（S5 `0x1_17CDA6F8`／S9 `0x1_17AF4AC0`）u64 | **0** | **0** |
| record 池整页 `0x1_17B5E000–0x1_17B80000` 的 u64 | **0**（全 range `0x1_17xxxxxx` 有 2,085 处引用 ⇒ 扫描器正常） | 同区 2,047 处引用，池地址 0 |
| 字符串 `StatPas/pas_info/pd_pixel/sdc_pdaf` | 各 0 | 各 0 |

### 1.2 判定

**program#0 不可能写 `record+0x1C68/+0x1C6C`**：
① 写者必须知道 record 地址（静态零引用，除非运行期指针传入，而链上无此传入面）；
② 即使收到 record 指针，要写门也必须出现 `+0x1C6C` 偏移（立即数/位移/字面量皆 0），
   或由更大的整块复制（如 `memcpy` 0x1598 B）间接覆盖——但 program#0 连 `0x22B8`/`0x120` 这类常量族都不存在关联站点（本轮邻近带 0 命中）。
③ **反面佐证**：program#0 的 record 结构知识应为 0——`record` 池 `PA 0x4_17B74398` 虽落在 MEM_MAP 的
   "RTOS BSS/系统内存窗口 `0x4_1464EE20–0x4_17D3A5F0`"内（◆ MEM_MAP），但 program#0 从不引用该页；
   该固定地址是 **compress_pr 侧的字面量契约**（17 处/池，见 §四），属跨程序固定共享缓冲，不是 RTOS 代码对象。

---

## 二、record 尾部结构（◆ 偏移，End 逐条直读；描述符格式回答，任务第 2 项）

`End 0xD3F920` 对 record（`x24`）的**读**清单（两遍打包：`0xD40688…0xD407F0` 与 `0xD40888…0xD409F0`，内容完全相同）：

```
带门子块（块基址, u32 门在块 +4）：
 +0xD20  (门 +0xD24)   +0x1020 (门 +0x1024)   +0x10E0 (门 +0x10E4)   +0x1138 (门 +0x113C)
 +0x1168 (门 +0x116C)  +0x12C8 (门 +0x12CC)   +0x1320 (门 +0x1324)   +0x1388 (门 +0x138C)
 +0x13C4 (门 +0x13C8)  ★+0x1C68 (门 +0x1C6C)  +0x1D88 (门 +0x1D8C)   +0x1E08 (门 +0x1E0C)
 +0x1E88 (门 +0x1E8C)  +0x1F08 (门 +0x1F0C)   +0x1F88 (门 +0x1F8C)   +0x2060 (门 +0x2064)
无门 u64 指针数组：   +0x2130, +0x2138, … , +0x21A8（16 项，0x2130–0x21B0）
```

- ★行 = PAS 描述符：**块区间 `record+0x1C68..+0x1D87` = 0x120 B**（由下一门 `+0x1D8C` 定界，◆ 由 End 门表推出）。
- 格式 ◇：`0x30 B 头 + 5×0x30 B strip 项`（StatPas 读 strip0 `+0x30/+0x34/+0x48/+0x4C`、strip1 `+0x60/+0x64/+0x78/+0x7C`，
  步进 **0x30**，与 `0x120 = 0x30+5×0x30` 完全吻合）；`+0x00` mode、`+0x04` 状态/门、`+0x0C` senStripNum、`+0x114/0x118/0x11A` 后续门。
- 说明：门语义 = **"该可选子块有效"**（`csel addr,xzr,ne`；为 0 ⇒ 传 NULL）。`+0x1C68` 与 `+0x1C6C` 紧邻 4 B，
  是"块首 u32 + 有效字 u32"的标准搭配（其它 15 个带门块同构）⇒ `+0x1C68` **不是指针而是内联块首**（End 用 `add x0,x24,#0x1c68`，◆）。
- **与 CE `pd_pixel`/`address_lsi` 的对应**：`pd_pixel` 在 StatPas 里硬编码 1（`0xCF0500`，◆ 旧证）；`address_lsi` 全链 0 处读写
  （○，deep_ce_command §六）。本描述符块内若有 `address_lsi`，只可能是 CE/PAS DMA 链运行期写入或 RTOS 侧，静态仍 ○；
  但 RTOS 侧已否定（§一），故候选只剩 CE 硬件回填/DMA 描述符链（○）。

---

## 三、交互链与"为什么视频路径没触发它"（任务第 3 项）

### 3.1 Begin→End 窗口（◆）

```
0xD3B4EC  mov x2,#0x22b8 ; 0xD3B518 bl 0x25c            ; memset(record,0,0x22B8)  ← 全记录清零
0xD3B51C  mov x2,#0xd20  ; 0xD3B528 bl 0x10a4           ; memcpy(record, plan, 0xD20)（plan=x20，调用者栈对象）
```
⇒ 尾部 `0xD20..0x22B8`（含 `+0x1C68` 块）**每周期被清零**，合法写者只能出现在同一周期 Begin 返回之后、End 读门之前。

### 3.2 消费者全在 compress_pr 内（◆）

```
End 0xD3F920：record→param+0x40（0xD40680）、★record+0x1C68→param+0x90（0xD40758–0xD4076C，门 0xD40760）
  → bl 0xFFD350 投递 → 统计线程 0xDE70B0（0xDE70FC bl 0xFFD8C0 取请求；0xDE7334 bl 0xDC9F00）
  → 分派器 0xDC9F00（0xDCA3B0 [ctx+0x318]←param+0x40；0xDCA490 [ctx+0x368]←param+0x90）
  → Isp_common_StatPas 0xCEEE80（入口门 0xCEEFE8 读 [ctx+0x318]+0xC98；0xCEF004 取 [ctx+0x368]+0xC，无 NULL 检查）
```
⇒ 记录/描述符**生产者与消费者同属 compress_pr**；program#0 无该结构知识 ⇒ "RTOS 回填"既不必要也无证据。

### 3.3 为什么 30p/APS-C 有、60p 没有：现有静态证据下最自洽的解释（◇）

1. End 的 16 个带门子块是**可选扩展块**：正常视频提交（Begin 8 点中的 Begin-only 路径 `0x89C0E0`）只填 plan 头 `0xD20`，
   尾部全 0（536 真机：`+0xC98/+0x1C68=0`、`+0xB64=010101`）⇒ 视频请求天然不带 PAS/PD 扩展。
2. 30p/APS-C 的 PD 若经 StatPas，则其"活跃记录"必然来自**另一 capture type**（End 族 14 个 per-type 提交点之一，§四），
   由该 type 的提交路径构建扩展块（含 `+0x1C68`）。60p(h1v3) 没进该 type（或 type 字段被 h/SDM 改掉后走了不带扩展的路径）。
3. 判据（可证伪，只读）：采 30p 录制中 `[ctx+0x318]` 的 `+0xC98/+0x1C68/+0x1C6C`；若非 0 ⇒ 成立；
   同时采 Begin thunk `0x8CB110` 的 LR 判别 capture 来源（E0，deep_video_record_source §四）。

---

## 四、写者候选集：14 个 per-capture-type End 族（○，本轮新发现的下一步入口）

全镜像中**每个 record 池 VA 各出现 17 次**：1 次在 Begin 字面量池 `0xD3F860–0xD3F888`，2 次在 `0xD42A38/0xD42F20`，
其余 **14 次**分散为 14 个**函数级字面量池**（约每 0x4E0 B 一个）：`0xD49CC0, 0xD4A1A0, 0xD4A6A8, 0xD4ABA0, 0xD4B158,
0xD4B660, 0xD4BB50, 0xD4C0E8, 0xD4C5D0, 0xD4CAB0, 0xD4CF90, 0xD4D470, 0xD4D980, 0xD4DE60`（±0x8）。

- 每个池的 5 个向量按序存放，例：`0xD49CC8=0x1_17B74398, 0xD49CD0=0x1_17B67338, 0xD49CD8=0x1_17B6DB68, 0xD49CE0=0x1_17B5E848, 0xD49CE8=0x1_17B62DC0`，
  前后还有 app rodata 指针（`0x1_1EBD8120/0x1_1EBD7218/0x1_1EBD7250`）⇒ 是"per-type capture 控制块 + 池表"数据面。
- **#1 = `file 0xD49D00`**（◆ 本轮反汇编）：与 End `0xD3F920` 同构——
  `bl 0xDF3A40` 全局门 → `[x19+4]` `ubfx #0x10,#4`（slot）+ `ubfx #0x14,#8`（type）→ `mov w0,#0x22B8; umaddl` 选池
  → `0x22B8` stride / `0x1000` 状态位 / 0x6000001 错误码，属**另一 capture type 的 End/submit 实现**。
- 生产者（若存在）最可能就在这 14 个函数体内，用**指针推进/表驱动**写尾部扩展块——这正是"编码级位移扫描"抓不到的形式
  （先例：`+0xC98` 的一个真实写者 `0x89BE60` 就是用 `add x0,#0xBC` + 循环而不是立即数 `0xC98`，deep_record_fill §〇-2）。
- **下一步（静态，~30 min）**：逐个反汇编 14 个入口，找 `str/strh/stp` 目标为 `record+(0xD20…)` 或 `+0x1C68..0x1D88` 的循环；
  若找到，即写者 + 触发条件（type 字段值 / 模式）；若 14 个都没有，则写者只能是 CE 硬件回填（○）或运行期数据注入。

---

## 五、S9 对照（任务第 4 项；◆ 否定）

| 环节 | S5 | S9 |
|---|---|---|
| End 打包 `param+0x90 ← record+0x1C68`（门 `+0x1C6C`） | `0xD40758–0xD4076C` | `0xD5F8E0–0xD5F8F4`（逐条相同，deep_ce_command §三） |
| End 双遍门清单 | @`0xD3F920` | @`0xD5EA90`（同构，本轮 S9 扫描命中 `0xD5F8E8/0xD5FAE8`） |
| app 全镜像 `+0x1C68/+0x1C6C` 位移命中 | 12+12 处：2=End 读，其余=寄存器/其它结构体族（无 record 语义） | 67 处：2=End 读，其余=同类寄存器/结构体族 |
| record 池 | 5 槽 `0x1_17B5E848…0x1_17B74398`（各 17 字面量） | **7 槽** `0x1_17B756BE8/0x1_17B758768/0x1_17B819DA0/0x1_17B81E338/0x1_17B8228D0/0x1_17B829130/0x1_17B82F990`（各 17 字面量；◇ 按与 S5 同法的 17 次频次识别） |
| program#0 对己方池/ctx 静态引用 | 全 0（◆） | 全 0（◆） |
| 60p PD 可用 | ✗ | ✓（外部实证） |

**判定**：静态上 S9 也**没有** `+0x1C68` 写者；"S9 60p PD 工作"不能用来证明"写者存在且 S9 有"。
两种自洽解释：(a) S9 60p 的 PD 不走这条 record 链（或走另一 capture type，其扩展块同样由运行期/数据面提供）；
(b) 写者是 CE/PAS 硬件回填，两侧都无 CPU 写者。**S9 差异应继续归因于** `0x67DCD0` 对 sysconf 块 `+0xC98` 的独立请求写意图
（deep_mode_templates §〇-5/§四）与 SDM24 v=1（strip=1 vs h1v3 strip=3）。

---

## 六、可行性判断与补丁点（任务第 5 项）

| 方案 | 内容 | 结论/风险 |
|---|---|---|
| **改 RTOS program#0** | 在 program#0 内"补"写者 | **无补丁点**（§一 ◆ 否定）——RTOS 不知道该结构、无偏移常量、无静态引用 |
| **改 RTOS 的其它组件** | postboot/其它 program 段 | 本轮未扫（时间盒），但消费者全在 compress_pr ⇒ 即便有组件填也需要 record 指针传入面，○ 低概率 |
| 只强开 record pas（E1/E2，现有计划） | 令 `+0xC98=1` 但门仍 0 | **危险**：StatPas 通过入口门后 `0xCEEFE4→0xCEF004` 直接取 `[ctx+0x368]+0xC`，`ctx+0x368=NULL` ⇒ 空指针/重启（◆ 代码直读） |
| app 静态模板 + End 改指 | `End 0xD40768 csel` 改为强制 `param+0x90 = &BSS_template(0x120B)` | 唯一"app-only 可写"的最小改点；但须先闭合 `+0x30` area/`+0x114 busy`/`address_lsi` 语义，否则 CE 面积/DMA 目标错（风险高） |
| 找真写者（推荐） | 14 个 per-type End 族（§四）逐个读；或 30p 只读采样判"写者是否模式相关" | 静态 ~30 min，可把"写者存在性"从 ○ 变 ◆；运行期采样需上机（另行过六道门） |

**S9 60p 的启示**：若 S9 60p PD 确实可用而同一条 StatPas 链两侧同构，则 **60p 断点更可能不在 `+0x1C68` 门**，
而在"S9 有、S5 无"的 `+0xC98` 请求意图（`0x67DCD0`）与 strip 几何（SDM v）。`+0x1C68` 门应作为**第二道缺口**记录：
即便把 `+0xC98` 打通，还须保证描述符有效，否则触发 StatPas 空指针（§六 第 3 行）。

---

## 七、证据分级与未闭环清单

| 结论 | 等级 | 依据 |
|---|---|---|
| program#0（S5/S9）无 `0x1C68/+0x1C6C` 指令/字面量/池引用 | ◆ | 本轮 capstone 全镜像扫描（§一数据表）；可复核 |
| app 仅 End 读该字段，其余位移命中=ISP/DISP 寄存器族 | ◆ | 本轮全镜像 + 逐站点反汇编（§〇-3） |
| Begin 全记录 memset 0x22B8 + memcpy 0xD20 | ◆ | `0xD3B4EC/0xD3B518/0xD3B51C/0xD3B528` |
| 描述符块 0x120 B / 0x30+5×0x30 / 门在 +4 | ◆ 偏移、◇ 语义 | End 门表 + StatPas 读法 |
| 14 个 per-type End 族（池字面量池地址清单） | ◆ 地址、○ 语义 | 本轮 raw u64 扫描 + 0xD49D00 反汇编 |
| 30p/APS-C 必有有效描述符（否则 StatPas 空指针） | ◇ 强推断 | 无 NULL 检查 + 30p PD 实证 |
| 写者=compress_pr 内 per-type 路径 | ◇ | 排除 program#0 + 结构与 Begin/End 窗口 |
| 写者在哪个函数 / 是否 CE 硬件回填 | ○ | 14 个函数未逐个读完；CE 回填无证据 |
| S9 60p PD 是否走本链 | ○ | 静态同构、无 S9 运行期采样 |

**未闭环 / 下一刀**：
1. 逐个反汇编 §四 的 14 个 per-type End 函数，找尾部扩展块（`+0x1C68..+0x1D88`）的构建/复制站点（静态，首选）。
2. 若 14 个全无：跑 **30p/APS-C** 录制中只读采样 `[ctx+0x318]` 的 `+0xC98/+0x1C68/+0x1C6C`（判据见 §三.3）；同时采 Begin thunk LR 判别 capture 来源。
3. 全否定后的收束结论：**`+0x1C68` 门是 CE/PAS DMA 描述符链的运行期产物，CPU 侧（app/RTOS）均无写者**；则 60p 修法必须从"进入正确 capture type / `+0xC98` 请求意图"入手，不能靠填这个块。

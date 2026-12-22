# deep-instance-base · `[ctx+0x318]` 写者、instance 基址推导、S5↔S9 字段对应（闭环 H1/H2）

> 子代理 `deep-instance-base`，2026-12-10 09:2x–10:1x（时间盒 50 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B）、
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1 / MC8259，36,127,440 B）与既有报告/产物；
> **未连相机、未碰 USB、未写 NAND/固件/DRAM、未跑模拟器** ⇒ 无上机动作，不涉及 `lumix_test_gate` 与台账。
> 换算：**file = VA − 图像基址**；S5 基址 VA `0x1_1CA36000`、S9 基址 VA `0x1_1C336000`。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 产物：`work/s9port/open/deep_instance_art/`（`scan318.py` / `scan_off.py` / `scan_disp.py` / `xref_fast.py` /
> `xref_data.py` / `lit_forward.py` / `find_ctx318_writer.py` / `key_evidence.txt` / `stores318.txt`）。

---

## 〇、结论（先看 8 条）

1. **◆ `[ctx+0x318]` 在 S5 全镜像只有一族写者，它们都做同一件事：把"统计请求对象 `req` 的 `+0x40`"拷进
   "每路统计上下文 `ctx` 的 `+0x318`"。** 不是写字面量基址。
   S5 主写点 = **file `0xDCA3B0`**（函数 `0xDC9F00`，ISP 统计分派器内）：
   `ldr x0,[x19,#0x40]`（`0xDCA3AC`）→ `str x0,[x20,#0x318]`（`0xDCA3B0`，word `0xF9018E80`），
   其中 `x19` = 函数第 2 入参（统计请求描述符），`x20` = 每路统计 ctx。
   同族兄弟写点（同指令形态、同 `req+0x40` 源）：`0xD803F0`、`0xD86080`、`0xD90018`、`0xDA7E8C`、`0xDA8CC4`（◆）。
   S9 同源写点 = **file `0xDF450C`**（word 同样 `0xF9018E80`；S5→S9 该簇平移 +0x2A15C）。
2. **◆ 消费者 ctx 的真实身份 = 每路统计上下文数组**：
   S5 `ctx = [literal file 0xDE6DA0 = 0x1_17CDA6F8] + ch×0xA18`（`0xDCA374/78/84`：`mov x0,#0xA18; mul; add`），
   入口先 `memset(ctx,0,0xA18)`（`0xDCA398 bl 0x1CA3625C`，file `0x25C`）；
   S9 `ctx = [literal file 0xE14520 = 0x1_17AF4AC0] + ch×0x13B8`（`0xDF44D0/0xDF44DC/0xDF44E0`）。
   与 529 §43.1 模拟器实测 `Isp_common_StatPas` 的 `x25 = 0x1_17CDA6F8` **完全吻合** ⇒ `ctx` 不是
   `0x1_0F81F000`，也不是 `0x1_0F81EFE0`；它是 DRAM 里一块固定的每路上下文数组。
   **而 `[ctx+0x318]` 指向的是 ISP `BeginCapturingFrame` 记录池里的一条 0x22B8 B 记录**（◇ 多源：池基址
   `0x1_17B5E848 / 0x1_17B67338 / 0x1_17B6DB68 / 0x1_17B74398 / 0x1_17B62DC0`，`work/s9port/g4_instance.md`
   §①/§④ ◆；模拟器实测轮换的 `0x1_17B74398` **正是这 5 个池之一**；机制见 §二.1）。记录由
   `memcpy(record, 调用者栈 begin_in, 0xD20)` 填充（file `0xD3B518 memset`/`0xD3B51C–0xD3B528`，
   本轮逐指令复核 ◆），End 侧按 `记录+0xC98`（4×0xC 循环）读 pas 使能（file `0xD40A1C` 起，◆）。
3. **◆ 因此 `[ctx+0x318]` 不是编译期基址常量，而是运行期指针**（= 统计请求 `req+0x40`）。
   `req` 本身来自运行期（分派器调用者 `0xDE7334` / `0xDE94C8` 用 `x1=[sp+0x60]`，该值由事件/队列 getter
   `0x1DA338C0` 提供）○ 生产者未闭环。**"instance = 0x1_0F81F000 还是 0x1_0F81EFE0" 这个二选一是伪命题**：
   两者都不是 `[ctx+0x318]` 的来源形态。
4. **◆ 4 个 S5 传播写者的绝对目标已逐字复核 = `0x1_0F81FC78`**（`[literal]=0x1_0F810000`；`add #0xF000`；
   `strb #0xC78`）：`0x1D5560`、`0x1D5EE0`、`0x62EE44/0x62EE68`、`0x1F7CC4` 全部命中同一绝对地址
   （其中 `0x1F7CC4` 另有一条写状态块缓存 `[state+0x5C78]`）。**没有一处写 `+0xC98`**。
5. **◆ "instance 基址比 writer 基址低 0x20（=0x1_0F81EFE0）⇒ 无 bug" 分支被排除**：
   u64 字面量 `0x1_0F81EFE0` 在 S5/S9 镜像中 **0 命中**；也无 `adrp+add`/指针表引用。
   即"让 读 `[inst+0xC98]` 恰好落到 写 `0x1_0F81F000+0xC78`"的唯一基址不存在。
6. **◆ S5 的 0x20 错位是真的，但发生在"结构版本边界"而不是"同一实例的 imm12 写错"**：
   - S5 sysconf 配置对象 `0x1_0F81F000`（init 函数 file `0x649210`）里：pas 默认值 `0x13` 在 **`+0xC78`**，
     而 **`+0xC98` = 0x2A30（几何常量）**（`0x649C04 strh 0x2A30→+0xC94`、`0x649C0C strh 0x2A30→+0xC98`）；
   - S5 begin_in 结构（打印器 `0x4D08EC`、消费者 `Isp_common_StatPas`）的 pas 槽在 **`+0xC98`**，
     打印器/消费入口都按 `+0xC98/CA4/CB0/CBC` 读；
   - S9 把 sysconf 结构对齐到了 `+0xC98`（S9 `0x67DD00 strb 0x13→+0xC98`；对应几何常量挪到 `+0xCB8`）。
   ⇒ **S5 自身两套结构不一致（sysconf 旧布局 pas@+0xC78 vs begin_in 新布局 pas@+0xC98），S9 已统一。**
7. **◇ 所以 H1/H2 判定**：
   - **H1（"instance=0x1_0F81F000 ⇒ 写 +0xC78 读 +0xC98 = 真 bug"）前提不成立**：运行期记录
     （529 §41.2/§43.1：模拟器活跃实例轮换 `0x1_17B76650→0x1_17B74398→0x1_17B7ABC0`；真机
     `0x1_15C0C1E0`/`0x1_16092920`）都不是 `0x1_0F81F000`；模拟器那组还**正好是 ISP 记录池成员**
     （g4_instance：池 `0x1_17B5E848/0x17B67338/0x17B6DB68/0x17B74398/0x17B62DC0`）。若真是该块，
     消费者读到的 `+0xC98` 低字节 = `0x30`（0x2A30 的低字节，非 0 也非 pas 值）——与"门关闭"不符。
   - **H2（配置/兄弟块 vs 运行期 begin_in/记录是不同对象，中间缺"含 +0x20 平移的转换"）得到支持**：
     传播写者写 `0x1_0F81F000`（S5 旧布局兄弟块，pas@+0xC78），消费者读的是 ISP 记录（= 调用者 begin_in
     的 memcpy 拷贝，新布局 pas@+0xC98）；二者在没有转换的情况下永不重合。S9 侧该兄弟块本身已是新布局
     `+0xC98`（o3_propagation §〇 更正 A），所以 S9 的同一份传播代码能对上；**S5 缺的正是这 0x20 的结构升级
     /转换**。且 S5 的 sysconf 克隆是**裸 memcpy 0x13FE，字节平移 0**
     （file `0x64D438`/`0x64EF18`：`memset(dst,0,0x1E58)` → `memcpy(dst, 0x1_0F81F000, 0x13FE)` →
     `bl 0x649210`；dst = `[literal file 0x64D4F0/0x64F118] = 0x1_160B9F60`）⇒ 克隆体
     `+0xC78=0x13`、`+0xC98=0x2A30` 原样平移，不会自己纠正 0x20。
8. **影响面**：`[ctx+0x318]`/begin_in pas 槽是**全模式、全统计通道共享**的层。任何"无条件把 5 处
   `strb #0xC78` 改 `#0xC98`"或"硬置使能"的补丁都会改变所有视频模式/所有请求的字段语义（违反
   "只影响 60p(h1v3)"）；真正的 0x20 修正必须落在**转换/实例供给层**并以运行期
   `[ctx+0x318]` 采样为判据（录制中采样，禁止事后读 DRAM）。

---

## 一、历史遍历（六道门①；本轮为离线静态任务）

实读：`work/s9port/open/deep_s9_request.md`（§三/§4.3/§4.4/§八）、`work/s9port/open/deep_ce_isp.md`
（§2.2/§2.5/§四）、`analysis/534-…`（§八）、`analysis/529-…`（§33.2/§34/§35/§41.2/§43.1/§45.1）、
`work/s9port/pas_writers.md`（经 deep_s9_request 引用）；产物复用 `work/s9port/port/pas_art/pas_lib.py`。
未实读：`HANDOVER/TASK-PREFLIGHT.md` 原文、`work/test-ledger/denylist.json` 原文（纯离线、无上机动作，
不触发门禁；但结论明确"禁止盲写 + 录制中采样"）。

| 症状/地址 | 历史结论 | 已证伪? | 与本例异同 |
|---|---|---|---|
| `[ctx+0x318]` = 活跃 begin_in；两机消费者都读 `[ctx+0x318]+0xC98` | deep_s9_request §4.4、deep_ce_isp §2.2（◆） | 未证伪（读侧确认） | 同址；本轮补写侧：**写者=req+0x40 拷贝**（◆） |
| H1：instance=`0x1_0F81F000`、S5 写 `+0xC78` 而读 `+0xC98` = 版本错位 | deep_s9_request §4.4 H1（◇强） | **前提本轮被削弱**（运行期实例≠该对象；-0x20 基址不存在） | 同题；本轮把它改写为"结构版本边界+克隆不平移" |
| H2：`0x1_0F81F000` 是配置模板、运行期 begin_in 是另一实例，缺转换 | deep_s9_request §4.4 H2（○） | 本轮升为 ◇：克隆路径裸 memcpy 已定位 | 同题；本轮给出克隆点 file 偏移与 dst |
| S9/S5 传播写者配对（S9 +0xC98 / S5 +0xC78）+ 源字段 | deep_s9_request §4.3（◆） | 未证伪 | 本轮逐字复核绝对地址 `0x1_0F81FC78` |
| `0x1_0F820000` = begin_in 静态字面量；A 实例 | 529 §33.4/§35.3（◆字面量） | 未证伪 | 本轮确认它是静态 begin_in 模板（file `0x5ECBB0`/S9 `0x61F968`） |
| 模拟器活跃实例轮换 `0x1_17B76650/…`；真机 ctx 与模拟器不同 | 529 §43.1（◆模拟器实测） | 未证伪 | 本轮用作"instance≠0x1_0F81F000"的证据 |
| 真正被 ISP 消费的 begin_in = `BeginCapturingFrame` 池记录（5 池、0x22B8 B、`memcpy 0xD20`、End 读 `记录+0xC98`） | `work/s9port/g4_instance.md` §①/§④（◆全镜像扫描） | 未证伪 | **本轮抽检复核**：memcpy `0xD3B51C–0xD3B528`、End `0xD40A1C` 逐指令一致；它解释了模拟器"轮换实例"=池记录 |
| S9 传播写者写的是"兄弟块 `0x1_0F81F000`"而非 begin_in `0x1_0F820000`；该块与 begin_in 同构（S9 侧 `+0xC98` = pas） | `work/s9port/open/o3_propagation.md` §〇 更正 A/§复核（◆） | 未证伪 | 与 S5 sysconf `+0xC78` 的差异正是本轮 0x20 结论的对照面 |
| 60p 根因 = 传感层 h2 + 请求层缺失（非本偏移） | 534 §八、deep_s9_request §五 | 未证伪 | 本轮不改变该结论；本偏移只是请求层的一个字段 |

---

## 二、`[ctx+0x318]` 写者清单（◆ 全镜像扫描）

扫描方法：① 全镜像所有"字节位移 0x318"的 STRB/STRH/STR/STR(64)/STP（`scan318.py`，S5 80 命中、
S9 85 命中）；② 用 ctx 基址字面量反查加载点 + 前向扫描（`lit_forward.py`）；③ 以 `req+0x40` 形态做
交叉确认。结论：**真正写"每路统计 ctx 的 +0x318"的位置全部是同一段初始化模板**：

| # | 机 | file | 指令 | 源 | 目标 ctx 基址/槽 | 备注 |
|---|---|---|---|---|---|---|
| 1 | S5 | `0xDCA3B0` | `str x0,[x20,#0x318]`（word `F9018E80`） | `ldr x0,[x19,#0x40]`（`0xDCA3AC`） | `0x1_17CDA6F8 + ch×0xA18` | 主分派器 `0xDC9F00`；同时 `+0x320←[req+0x48]`、`+0x3A0←[req+0xC8]`、`+0x420←[req+0x148]`、`+0x328/3A8/428/330…` |
| 2 | S5 | `0xD803F0` | `str x0,[x21,#0x318]` | `ldr x0,[x19,#0x40]`（`0xD803EC`） | `[literal x20+0xCF0]` 单实例 | 同模板另一统计通道 |
| 3 | S5 | `0xD86080` | `str x0,[x20,#0x318]` | `ldr x0,[x19,#0x40]`（`0xD8607C`） | `[x21+0xA10]`，先 `memset 0xA18`（`0xD86068`） | 同模板 |
| 4 | S5 | `0xD90018` | `str x1,[x26,#0x318]` | `ldr x1,[x25,#0x40]`（`0xD90014`） | `x26=x22+x28`，槽内偏移 | 同模板 |
| 5 | S5 | `0xDA7E8C` | `str x1,[x27,#0x318]` | `ldr x1,[x26,#0x40]`（`0xDA7E88`） | `x27=x24+x28` | 同模板 |
| 6 | S5 | `0xDA8CC4` | `str x0,[x27,#0x318]` | `ldr x0,[x26,#0x40]`（`0xDA8CC0`） | `x27` | 同模板 |
| 7 | S9 | `0xDF450C` | `str x0,[x20,#0x318]`（word `F9018E80`） | `ldr x0,[x19,#0x40]`（`0xDF4508`） | `0x1_17AF4AC0 + ch×0x13B8` | S5#1 同源（平移 +0x2A15C）；+0x320/3A0/420 同构 |

**ctx 身份（◆）**：S5 主分派器 `0xDC9F00` 内，`0xDC9F2C adrp x22,#0x1D81C000; 0xDC9F30 ldr x20,[x22,#0xD50]`
→ 字面量 file `0xDE6D50` = **`0x1_0FAB2970`**（分派器管理器对象，非消费者 ctx）；真正传给
`Isp_common_StatPas` 的 `x0` 来自 `0xDCA374..0xDCA384`（`0xA18` × ch + `0x1_17CDA6F8`，`memset` 后逐字段
从 `req` 拷）。S9 同构：管理器 = file `0xE144D0` = `0x1_0FAB9E60`；每路 ctx 基址 = file `0xE14520` =
`0x1_17AF4AC0`，槽 `0x13B8`。

> 另注：`Isp_common_setSenConfig`（`0xCD6C60`）在 `0xCD6CA8 ldr x7,[x0,#0x318]` 读同一字段，`x0` 由调用者
> `0xD6DDC0` 以 `x0=x19` 传入（另一条 ctx 路径）；`+0x318` 是 ISP 公共层通用的"活跃 begin_in"指针。

### 二.1 `[ctx+0x318]` 指向什么（◆ 记录池模型，复核 g4_instance）

`work/s9port/g4_instance.md` §①/§④（◆ 全镜像 numpy 扫描）给出并本轮抽检复核（◆）：

1. **真正被 ISP 消费的 begin_in = `BeginCapturingFrame` 内部池记录**：5 个池
   `0x1_17B5E848 / 0x1_17B67338 / 0x1_17B6DB68 / 0x1_17B74398 / 0x1_17B62DC0`，记录长 `0x22B8`。
   Begin（file `0xD3B080` 起）从池分配记录 → `memset(0x22B8)` → **`memcpy(记录, 调用者栈 begin_in, 0xD20)`**
   （本轮复核：`0xD3B518 bl memset`；`0xD3B51C mov x2,#0xD20`；`0xD3B520 mov x1,x20`；`0xD3B524 mov x0,x23`；
   `0xD3B528 bl memcpy`）⇒ **记录与调用者 begin_in 同偏移**，不改变布局。
2. End（file `0xD3F920` 起）按 `param.process_id` 找回记录，从 **`记录+0xC98`** 起按 4×0xC 循环读 pas 使能
   （本轮复核：`0xD40A1C ldrb w0,[x19]`、`0xD40A2C add x19,x19,#0xC`）⇒ 消费者读的就是**记录的新布局 +0xC98**。
3. **模拟器实测活跃实例 `0x1_17B76650 → 0x1_17B74398 → 0x1_17B7ABC0`（529 §43.1）与 5 个池基址吻合**
   （`0x1_17B74398` 是池之一；另两个也落在池区间内）⇒ `[ctx+0x318]` 轮换 = 不同池记录，不是"随机堆对象"。
4. 推论（◇）：**活跃 begin_in 的布局由"调用者栈 begin_in"决定**（memcpy 0xD20 原样进记录），
   消费者按新布局 `+0xC98` 读；因此任何把 pas 值送进消费者的路径都必须让"调用者栈 begin_in 的 `+0xC98`"
   拿到值。S5 的 4 个传播写者写的是 `0x1_0F81F000` 块的 `+0xC78`（§四），**既不是该栈对象，也不是 +0xC98**
   ⇒ 值到不了记录/消费者。

---


## 三、instance 基址推导：所有候选与 ±0x20 关系

| 候选基址 | 引用证据 | +0xC98 处是什么 | 与 writer base `0x1_0F81F000` 的关系 |
|---|---|---|---|
| **`0x1_0F81F000`** | 56 个 u64 字面量槽（S5）；S5 sysconf init `0x649210` 的克隆源；deep_s9_request §2.5 的 S9 模板 | S5：**0x2A30 几何常量**（file `0x649C0C strh`）⇒ 低字节 0x30；S9：0x13（pas 默认，已对齐） | 写者在 `+0xC78`=`0x1_0F81FC78`；若它是 instance，消费者读 `0x1_0F81FC98`（差 0x20，读过 0x30） |
| **`0x1_0F810000+0xF000`** | 同上（同一地址） | 同上 | 同上（相等） |
| **`0x1_0F820000`** | 静态 begin_in 模板：S5 字面量 file `0x5ECBB0`、S9 file `0x61F968`；A 实例（529 §35.3） | begin_in 布局：pas 槽 = `+0xC98`（打印器 `0x4D08EC` 依据） | 读绝对地址 `0x1_0F820C98`；写者不触及 |
| **`0x1_0F81EFE0`**（writer base −0x20） | **全镜像 0 命中**（u64 字面量、adrp+add、指针表均无） | —（该对象不存在） | 只有它会令 读=`0x1_0F81FC78`=写；**不可达** |
| **`0x1_0F820000−0x1000`** | = `0x1_0F81F000`（同第一行） | — | — |
| **`0x1_160B9F60`** | S5 sysconf **克隆目标**：`0x64D438`/`0x64EF18` 两处 `memset 0x1E58`+`memcpy 0x13FE from 0x1_0F81F000`+`bl 0x649210`（◆） | 克隆体按字节平移：`+0xC78=0x13`、`+0xC98=0x2A30`（不做 0x20 修正） | sysconf 类对象（非 begin_in 类，◇；类别 ○） |
| **运行期实例** `0x1_17B76650/0x1_17B74398/0x1_17B7ABC0`（模拟器） | 529 §43.1（◆模拟器实测，`[x25+0x318]` 轮换） | 实测 `+0xB64=1、+0xC98/CA4/CB0/CBC=1` | 与 writer 目标完全不同的对象 |
| **运行期实例** `0x1_15C0C1E0`/`0x1_16092920`（真机，529 §43.1 记录） | 529（历史真机观测） | 真机 v3.30 段记录 `begin_in+0xB64=2、+0xC98=1`（529 §45.1） | 同上 |
| **ISP begin-capture 记录池** `0x1_17B5E848/0x1_17B67338/0x1_17B6DB68/0x1_17B74398/0x1_17B62DC0`（记录 0x22B8 B） | g4_instance §①/§④（◆）；本轮复核 `memcpy(记录,调用者栈 begin_in,0xD20)` @file `0xD3B518–0xD3B528`、End 读 `记录+0xC98` @`0xD40A1C`（◆） | 记录 = 调用者 begin_in 的**同偏移**拷贝 ⇒ begin_in 新布局：pas 槽在 `+0xC98` | **这才是消费者读的实例**（模拟器轮换值 `0x1_17B74398` 是池之一）；与 writer 目标 `0x1_0F81F000` 完全不同对象 |

**最可能结论（◇ 强）**：
1. `[ctx+0x318]` = 统计请求 `req+0x40` 携带的**运行期 begin_in 指针**；结合 g4_instance 的记录池模型，
   它就是 **`BeginCapturingFrame` 池记录**（`0x22B8` B，Begin 时 `memcpy(记录, 调用者栈 begin_in, 0xD20)`，
   End/统计请求时把记录指针送进 `req+0x40`）。`ctx` 本身是每路统计上下文数组
   （`0x1_17CDA6F8+ch×0xA18`），**不是** `0x1_0F81F000`/`0x1_0F81EFE0`。
2. 观察到的实例（模拟器池记录/真机记录）都不等于 `0x1_0F81F000`；`0x1_0F81EFE0` 根本不存在 ⇒
   "instance = writer base −0x20 ⇒ 无 bug"**不成立**。
3. 真正的 0x20 问题是 **S5 内部结构版本不一致**：配置/兄弟块类结构 pas@`+0xC78`，begin_in/ISP 记录类
   结构 pas@`+0xC98`；S9 已把前者对齐到 `+0xC98`（o3_propagation §〇 更正 A：S9 传播目标
   `0x1_0F81F000` 是"与 begin_in 同构的兄弟块"，其 `+0xC98` 即 pas）。S5 的传播写者写兄弟块的 `+0xC78`，
   消费者读 ISP 记录的 `+0xC98`；两者之间**没有任何点执行 +0x20 平移**（克隆 `0x13FE` 裸 memcpy 已证）。
4. 若未来运行期采样发现某模式 `[ctx+0x318] == 0x1_0F81F000`，则 H1 的"同一对象 0x20 错位"成立，
   但该对象 `+0xC98` 是 0x2A30 而非 pas，届时仍需修转换而不是只改 imm12（见 §五）。

---

## 四、S5↔S9 字段对应表（本轮复核；◆ 除注明）

| 语义 | S5（file / 字面量 / 绝对地址） | S9（file / 字面量 / 绝对地址） |
|---|---|---|
| 每路统计 ctx 数组基址 | `0x1_17CDA6F8`（lit file `0xDE6DA0`），ch 槽 `0xA18` | `0x1_17AF4AC0`（lit file `0xE14520`），ch 槽 `0x13B8` |
| 每路 ctx `+0x318` 写者 | `0xDCA3B0`（+5 个同族；src `req+0x40`） | `0xDF450C`（src `req+0x40`） |
| 统计分派器管理器对象 | `0x1_0FAB2970`（lit file `0xDE6D50`） | `0x1_0FAB9E60`（lit file `0xE144D0`） |
| PAS 使能传播写者 | `0x1D5560`/`0x1D5EE0`/`0x62EE44`/`0x62EE68`/`0x1F7CC4`；目标 `0x1_0F81F000+0xC78`=`0x1_0F81FC78` | `0x1DBF30`/`0x1DC8B0`/`0x60DAB0`/`0x65D180`；目标 `0x1_0F81F000+0xC98`=`0x1_0F81FC98` |
| 传播源 | `A=0x1_16092920`（状态块）+ `A+0x4BDA` / 缓存 `A+0x5AAC` | `O=0x1_16523000` + `O+0x4A22` / 缓存 `O+0x5A14` |
| sysconf 配置模板 | `0x1_0F81F000`（init `0x649210`）；pas 默认 `0x13`@`+0xC78`；`+0xC98=0x2A30` | `0x1_0F81F000`（init `0x67DCD0`）；pas 默认 `0x13`@`+0xC98`；几何 `0x2A30`@`+0xCB8` |
| sysconf 克隆 | dst `0x1_160B9F60`：`memset 0x1E58`+`memcpy 0x13FE from 0x1_0F81F000`+`bl 0x649210`（`0x64D438`/`0x64EF18`） | dst `0x1_1654F8D0`/`0x1_1654DA50`：`memset 0x1E78`+`memcpy 0x143D from 0x1_0F81F000`（deep_s9_request §2.5，采信） |
| begin_in 静态模板 | `0x1_0F820000`（lit file `0x5ECBB0`） | `0x1_0F820000`（lit file `0x61F968`） |
| begin_in pas 槽（消费者） | `+0xC98/CA4/CB0/CBC`（打印器 `0x4D08EC`、`Isp_common_StatPas`/`setSenConfig`） | `+0xC98/CA4/CB0/CBC`（打印器 `0x504A60`；消费者 file 平移 +0x1F540 的 `0xD0E3C0` 起） |
| 每路 ctx 返回状态槽 | `ctx+0x4B4`（`0xDD011C str w0,[x27,#0x4B4]`） | 同构（deep_ce_isp §2.5） |

**关于 S5 传播写者目标基址的逐字复核（◆）**：
- `0x1D5560`：`x19=[file 0x1D5590]=0x1_16092920`；`x1=[file 0x1D5598]=0x1_0F810000`；`add x1,#0xF000`
  （`0x1D5560` 之前）→ `strb w0,[x1,#0xC78]`（word `0x3931E020`，`+0xC78` 字段）⇒ **`0x1_0F81FC78`**；
  第二份 `strb w0,[x19+0x5AAC]`（状态块缓存）。
- `0x1D5EE0`：`x19=[file 0x1D62F0]=0x1_16092920`；`x1=[file 0x1D6300]=0x1_0F810000`；`+0xF000`；
  `strb #0xC78`（word `0x3931E020`）⇒ `0x1_0F81FC78`；缓存 `x19+0x5AAC`。
- `0x62EE44`/`0x62EE68`：`x1=[file 0x62EE88]=0x1_0F810000`；`+0xF000`；`strb #0xC78`（两分支同 word）
  ⇒ `0x1_0F81FC78`；缓存 `x19+0x5AAC`。
- `0x1F7CC4`：`x0=[file 0x1F8ED0]=0x1_0F810000`；`+0xF000`；另有 `strb w1,[x0,#0xE44]`；
  `x20+0x5000` 后再 `strb w1,[x20,#0xC78]`（状态块缓存，非共享目标）。
⇒ **4 个写者都没有写任何 `+0xC98`**；消费者读的是 `[ctx+0x318]+0xC98`。若 `[ctx+0x318]` 恰为
`0x1_0F81F000` 则两者差 0x20；若为运行期实例则根本是两对象。**两种情况下写者值都到不了消费者**。

**S5 全镜像"直接写 +0xC98"清单（◆ `scan_disp.py s5 0xC98`，共 6 条）**：
`0x2CAC58 strh`、`0x4A4D00 strh`、`0x4AF458 strb wzr`、`0x649C0C strh w2=0x2A30`（sysconf 几何）、
`0x689900 strb wzr`、`0x6E01C0 strh`。**没有一条是"把 0/1 使能值写成非零字节到 +0xC98"**（o3_propagation
§〇 同结论：S5 `strb #0xC98` 只有 2 条且都是 `wzr`）。邻域同样稀疏：`+0xC90` 8 条、`+0xC94` 6 条、
`+0xC9C` 8 条、`+0xCA0` 9 条，除请求构造簇 `0x5EC434`（`strb w0,[x21,#0xC9C]`，见 §七-4）外均为
清零/常量。
⇒ **S5 的 begin_in/请求对象 +0xC98 不可能由"直接字节写"被置 1；值只能来自结构拷贝（memcpy/逐字段映射），
这正是"转换层"存在的原因，也是 H2 的落点。**

---

## 五、最小修正与影响面（离线改动单；上机前必须另过六道门）

> 本轮未做任何运行期验证；以下全部是"若/则"提议，**禁止盲改**。

| 方案 | 改什么（file / 原字节 → 新字节） | 前提 | 影响面 | 评估 |
|---|---|---|---|---|
| **F0（先做，只读）** | 录制中采样 `[ctx+0x318]`（PA `0x4_17CDA6F8+0x318`）与其 `+0xC98/CA4/CB0/CBC/+0xB64`，30p/60p 各一轮 | 无 | 无 | **唯一能判定 H1/H2 的判据**；`ctx` 每次 memset 后重建，必须"录制中采样"（cave/hook），禁止事后读 DRAM |
| **F1（仅当采样证明 instance=`0x1_0F81F000`）** | 5 处 `strb` imm12 `0xC78→0xC98`（指令字 +0x8000）：`0x1D5560` `20 e0 31 39`→`20 60 32 39`；`0x1D5EE0` 同；`0x62EE44`/`0x62EE68` 同；`0x1F7CC4` `81 e2 31 39`→`81 62 32 39` | instance 确为该对象；且确认 pas 槽语义（该对象 +0xC98 当前是 0x2A30 低字节） | **全部模式/全部视频请求**（无条件；非 60p-only） | 低收益高影响：若 instance 非该对象则完全无效；即便有效也把几何常量区当 pas 槽写，语义可疑 |
| **F2（语义正确方向）** | 在**转换/实例供给层**修正 0x20。按记录池模型，值要想到达消费者，必须落到"调用者栈 begin_in 的 `+0xC98`"（随后被 `memcpy 0xD20` 带进 ISP 记录）。候选：① S5 兄弟块（`0x1_0F81F000`，旧布局 `+0xC78`）→ 请求/栈 begin_in（新布局 `+0xC98`）的转换点补 0x20 平移；② S5 sysconf 克隆点（`0x64D438`/`0x64EF18` 的 `memcpy 0x13FE` 后）按 begin_in 布局重映射；③ 或修 `req+0x40` 的提供者，让活跃实例 = 布局正确、已含 pas 的对象 | 需 F0 采样确定活跃实例与转换链（`req` 生产者/栈 begin_in 构造者 ○） | 若按模式/h 门控可做到 60p-only；否则仍全模式 | **推荐方向**：与 deep_s9_request §6.3 L2/§七 一致；需要运行期证据才能定位具体 site |
| **禁止** | 改消费者 `Isp_common_StatPas`/`setSenConfig`；硬置 `[ctx+0x318]+0xC98=1`；改 CE `pd_pixel`/DMA 描述符；事后读 DRAM 判字段 | — | 全模式/破坏性 | 违背 denylist 与"录制中采样"铁律 |

**影响面（共享层）**：`[ctx+0x318]` 的解引用与 4 个 pas 字节是**所有视频模式、所有统计通道**共用；
`req+0x40` 的拷贝点在 6 个统计通道初始化函数里重复出现（§二）。任何无条件改动都跨模式生效。

---

## 六、若"不错位"分支（供对照）：30p 有 PD / 60p 无 PD 谁写该字段

- 该字段的"合法写者"= 每个统计请求到达时，被 `memcpy 0xD20` 带进 ISP 记录的那个"调用者栈 begin_in"
  在 `+0xC98` 处的值（记录/实例由视频请求/上游 pipeline 构造；`0x7AD010` 填充 calc_in 侧输出描述符、
  S9 式传播写者、clone 路径都可能参与，deep_ce_isp §五 D1）。**写者本身无 h/SDM/帧率判据**
  （◆ 逐指令，§二/§四）。
- 30p 有 PD / 60p 无 PD 的差异不在该写者的代码里，而在上游输入：
  ① 传感器 SDM 的 h（FF 1080p59.94 = eSM42/SDM18，h=2 ⇒ 相位片内相加，物理无 PD；h1v3 才改 SDM10/h=1，
     534 §八/§5.2）；② 请求层是否为该模式提供含 pas 使能的 begin_in 实例/模板（534 §八 结论：模板 P 全模式恒 0，
     60p 只在 h1v3 后修了传感层，请求层未修）。
- 因此即使 instance 基址无错位，"60p 不写"也应解释为**请求/实例内容按模式不同**（○ 未定位到逐模式
  实例选择点），而不是这四个传播写者或 `[ctx+0x318]` 写者按模式分支。

---

## 七、未闭环（○）与下一刀

1. **`req` 生产者**：分派器调用者（S5 file `0xDE70B0` 函数内 `0xDE7334`、`0xDE8xxx` 函数内 `0xDE94C8`）
   的 `x1=[sp+0x60]` 来自事件/队列 getter `0x1DA338C0`（w0=1, x1=&buf, w2=-1）；该 getter 如何写 8 字节
   payload 尚未逐指令闭环（函数体 0x300 B，未见显式 `str [x1]`，疑经子调用/内联，○）。
2. **`req+0x40` 的赋值者**：未找到把 `0x1_0F81F000`/`0x1_0F820000` 写入某对象 `+0x40` 的静态点
   （lit_forward 扫 60 条窗口无命中）⇒ 该字段很可能由事件 payload/外部组件（RTOS/共享内存）运行期写入，○。
3. **克隆目标 `0x1_160B9F60` 的对象类**：字节布局来自 sysconf 模板（pas@+0xC78、几何@+0xC98），
   是否被当作 begin_in 实例使用未证（○）。
4. **"兄弟块 `0x1_0F81F000`（S5 旧布局 +0xC78）→ 调用者栈 begin_in（新布局 +0xC98）"的转换点**：本轮
   未定位到（S5 内既没找到把该块 `+0xC78` 写到 begin_in `+0xC98` 的 store，也没找到反向的拷贝）；
   o2_pas_output §三已证 fill `0x7AD010` 不写 `begin_in+0xC98..`。这是"S5 缺的那一步"的最可能落点。
   **候选线索（○）**：begin_in 模块簇 `0x5EBxxx–0x5ECxxx`（使用静态字面量 `0x1_0F81F000`/`0x1_0F820000`
   的函数族）里有一个巨型"请求结构构造/字段映射"函数，逐字段从 context（`[ctx+0xB28]/[ctx+0xB30]`）
   拷到请求对象：已见 `0x5EC434 strb w0,[x21,#0xC9C]`、`0x5EC464 strb w0,[x21,#0xC8F]`、
   `0x5EC46C strb w0,[x21,#0xC90]`、`0x5EC47C strb w0,[x21,#0xC91]`（x21=base+0x1000），
   `+0xC98` 不在这些直接写里 ⇒ 很可能由循环/宽写或从兄弟块 `+0xC78` 的字段映射完成（需反向解析该
   函数族，或运行期对比兄弟块 `+0xC78` 与 begin_in `+0xC98` 是否同帧联动）。下一刀优先级最高。
5. **真机活跃实例**：529 §45.1 的 `begin_in+0xC98=1` 来自 v3.30/v4.x 的历史记录（cave 采样 `[ctx+0x318]`），
   无法在离线复核；相机当前按用户决定暂缓真机，故 H1/H2 的最终判定必须等"F0 录制中采样"。

## 八、可复跑

```bash
source work/mac/env.sh
cd "$LUMIX_ROOT"
# 0x318 全镜像写者扫描（S5/S9）
.venv-mac/bin/python work/s9port/open/deep_instance_art/scan318.py > /tmp/stores318.txt
# 每路 ctx 基址字面量反查 + 前向扫描（只报 0xDCA3B0 一处）
.venv-mac/bin/python work/s9port/open/deep_instance_art/lit_forward.py s5 0x117CDA6F8 0x318 80
# 传播写者目标复核
.venv-mac/bin/python work/s9port/open/deep_instance_art/lit_forward.py s5 0x10F81F000 0x318 60
# 任意位移的直接写者扫描（+0xC98 / +0xC78 / +0xC90 邻居）
.venv-mac/bin/python work/s9port/open/deep_instance_art/scan_disp.py s5 0xC98
# BL/B 快速 xref（numpy）
.venv-mac/bin/python work/s9port/open/deep_instance_art/xref_fast.py s5 0xCEEE80 0xDC9F00
```
本轮全部关键现场反汇编已固化：`work/s9port/open/deep_instance_art/key_evidence.txt`（278 行，含
§二/§三/§四 所有引用窗口的文件偏移+原始字节）。

**边界声明**：本报告为纯离线静态分析；未上机、未跑模拟器、未写任何字节、未调用 `lumix_test_gate`
（无上机动作）。所有运行期数值均引用 `analysis/529-…` 的历史记录并标注来源，不是本轮新实验。

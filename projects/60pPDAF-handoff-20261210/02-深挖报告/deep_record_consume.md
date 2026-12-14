# deep-record-consume · `req+0x40` 语义与生命周期、Begin→End→0xDC9F00→StatPas 时序、实例覆盖竞态、S9 对照

> 子代理 `deep-record-consume`，2026-12-10 10:3x–11:2x（时间盒 50 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）与
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1 / MC8259，36,127,440 B，VA 基址 `0x1_1C336000`）及既有报告。
> **未连相机、未碰 USB、未跑模拟器、未写任何字节** ⇒ 无上机动作，不涉及 `lumix_test_gate`/台账；文中任何采样建议均需另过六道门。
> 换算：**file = VA − 图像基址**；PA = VA + `0x3_00000000`。证据等级：**◆ 指令直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 产物：`work/s9port/open/deep_record_consume_art/{scan318.py,dump.py}`（本轮全部结论可一键复核）。

---

## 〇、结论先行（回答“是不是同一条、绑定是否可靠”）

1. **◆ `req` 不是“随便哪个请求对象”，它 = ISP_EndCapturingFrame 在自栈上构建、再投递给统计消费者的 0x200 B “记录交付描述符”。**
   End（file `0xD3F920`）用 `[sp+0x70]`（由 `0x1DA34F40(ch=…, &[sp+0x70], 0)` 分配、`0xD40664 memset(…,0,0x200)` 的 0x200 B 消息缓冲）当 `req`：
   `0xD4065C memset(req,0,0x200)`（`0xD40648 mov w2,#0x200`、`0xD40664 bl 0x1CA3625C`），随后逐字段填：
   `+0x10`=请求类型（w22）、`+0x14`=`[x20+4]`(process_id)、`+0x30`=x20(捕获请求描述符)、`+0x38`=x23(outblock)、
   **`+0x40`=x24（Begin 记录池记录指针）**、`+0x48/+0x50/+0x58/+0x60…`=记录内各子块指针（按记录里长度字段非零 `csel` 选出）、`+0x1F0`=`记录+0x22B0`。

2. **◆ `req+0x40` 的唯一写者就是 End 本体：`0xD40680 str x24,[x1,#0x40]`**（x1=`[sp+0x70]`=req）。
   `x24` 由 End 用 `param.process_id` 反算：`0xD3FA10 ubfx x24,w22,#0x10,#4`（池内序号）、`0xD3FA14 ubfx w22,w22,#0x14,#8`（类型→池）、
   `umaddl x24,w24,#0x22B8,xpool`（`0xD3FA74` / `0xD3FE94` / `0xD3FF64` 三条池路径）。
   ⇒ **`req+0x40` 指向的确实就是 BeginCapturingFrame 给该请求建的那条 0x22B8 B 记录**（池 `0x1_17B5E848/…` 成员），不是别的块。
   记录地址与 Begin 的关系是**同一个 `process_id` 的逆映射**（Begin 把 `request_id,process_id` 写进调用者 outblock `0xD3B53C stp w0,w19,[x21]`；End 从 `param+4` 取 process_id 找回记录）。

3. **◆ 下游 `[ctx+0x318]` = `req+0x40` 的原样拷贝，不存在第二跳语义**：
   统计分派器 file `0xDC9F00`（入参 `w0=ch`、`x1=req`）在 `0xDCA374–0xDCA3B0`：
   `mov x0,#0xA18; mul x1,ch,x0; x21=[lit file 0xDE6DA0=0x1_17CDA6F8]; x20=x1+x21; memset(x20,0,0xA18)`，
   然后 `0xDCA39C ldr x0,[req+0x30]; ldr w0,[x0,#4]; str w0,[ctx+0]`（ctx+0=process_id）、
   **`0xDCA3AC ldr x0,[req+0x40]; 0xDCA3B0 str x0,[ctx+0x318]`**、`+0x320←req+0x48`、`+0x3A0←req+0xC8`、`+0x420←req+0x148`、`+0x328/3A8/428/330…`。
   ⇒ **消费者 `Isp_common_StatPas` 读的 `[ctx+0x318]+0xC98` 与视频 Begin 建的记录是“同一指针族”**（身份绑定可靠）。

4. **◆ 但“绑定可靠”只到“指针身份”为止，内容生命周期不安全（三个独立风险）：**
   - **风险 A（记录槽被提前释放）**：End 在投递后立刻 `0xD40D20 strb wzr,[x24,#0x22B0]` 清占用位 ⇒ 该记录槽对下一次 Begin 立即可复用
     （Begin 分配器在池内循环找 `[record+0x22B0]==0` 的槽：`0xD3B3B8/0xD3B410 ldrb w2,[x24,#0x2b0]; cbz`，5 个池按请求类型选）。
     消费者若在下一帧 Begin 之后才读，读到的是“同槽新记录”。
   - **风险 B（ctx 每次事件整体重写）**：分派器先 `memset(ctx,0,0xA18)` 再逐字段填 ⇒ `[ctx+0x318]` 在窗口内为 0，且永远是**该通道最近一次事件**的记录指针，不是“视频请求专属”。
   - **风险 C（通道共用）**：`0xDC9F00` 只有 2 个调用者（file `0xDE7334`、`0xDE94C8`，分别传 `ch=0`/`ch=1`），各通道 ctx 由**每次事件覆盖**；
     若视频与 still/其它 Begin 路径的请求被投到同一通道，消费者在事件交替时会读到 pas=0 的记录。

5. **◇ 视频记录本身在 S5 也是 pas=1**：视频唯一提交路径 `0x89C0E0` 调构建者 `0x89BE60`（`0x89C524`）把
   `plan+0xC98/CA4/CB0/CBC` 写成 `!eep_fix+0x188D8.bit13=1`（`0x89F898` 源）；still 五池路径 pas 恒 0。
   因此“60p 消费者读到 still 记录（pas=0）”只会发生在 **通道被共用 + 事件交替** 的场景，不是视频常态。

6. **◆ S9 同构、且同址语义一致**：S9 End `0xD5EA90` 在 `0xD5F808 str x24,[x1,#0x40]`（前一条 `0xD5F804 stp x20,x23,[x1,#0x30]`、`0xD5F7F8 str w22,[x1,#0x10]` 与 S5 逐指令同构）；
   S9 分派器 file `0xDF4050`（`0xDF44D0 mov x0,#0x13B8; mul; 0xDF44DC ldr x21,[lit file 0xE14520=0x1_17AF4AC0]; memset(ctx,0,0x13B8)`；
   **`0xDF450C str x0,[ctx+0x318]`**，src `0xDF4508 ldr x0,[req+0x40]`）；调用者两条 `0xE15AEC`(ch=0)/`0xE17D10`(ch=1)。
   ⇒ **S9 消费者拿到的也是“该请求 Begin 记录”的指针，机制与 S5 完全相同**。S9 60p 能拿到 pas=1 不能归因于本链（本链两机同构）；
   与 534/deep_s9_submit 一致：真正差异在请求层（S5 `P+0xE64=0` @`0x847F38` / S9 `+0xD6C=0`）及 CE 调度，不在记录消费层。

7. **判定**：
   | 问题 | 判定 |
   |---|---|
   | “被填 pas=1 的记录” vs “消费者 `[ctx+0x318]` 读到的记录”是否同一条？ | **是同一指针（该请求的 Begin 池记录）**；◆ 由 `req+0x40` 单写者 + `ctx+0x318←req+0x40` 单链保证 |
   | 绑定可靠吗？ | **身份可靠（指针来源唯一）；内容/时序不可靠**：槽提前释放可复用、ctx 每事件 memset+覆盖、通道可被其它事件覆盖 |
   | 60p 消费者读到的记录可能来自 still（pas=0）吗？ | **可能但需条件**：still 与视频请求映射到同一通道（`ch`）且事件交替；视频常态下通道内最新事件即视频记录 ⇒ 需 L0 采样判定 |
   | 是否可解释 S5 60p 无 PDAF？ | **不能**（两机本链同构；且 S5 视频记录 pas=1）⇒ 与 534「最早断点在请求层」自洽 |

8. **只读采样建议（录制中采样，禁止事后读 DRAM；上机前另过六道门）**：PA 采样式
   `ctx = 0x4_17CDA6F8 + ch*0xA18`（S9 = `0x4_17AF4AC0 + ch*0x13B8`），一次采集 **6 个字段**：
   `ctx+0x318`(记录指针)｜`ctx+0`(=process_id，判“最新事件是谁”)｜记录 `+0x22B0`(=1 仍在用 / =0 已释放⇒有复用风险)｜
   记录 `+0xC98/+0xCA4`(pas 门)｜记录 `+0xB64`(=0 栈 plan 记录 / =2 静态模板族，判实例族)｜`ctx+8`(PD 帧号，判“没触发/生效被清”)；
   同包加 **Begin thunk `0x8CB110` 与 End thunk `0x8CB210` 的 LR 计数**（直接判定 60p 走哪条提交路径、Begin↔End 是否同帧配对）。
   S9 同采样 + 其一并对照。

---

## 一、历史遍历（六道门①；本轮为离线任务，未实读 HANDOVER/denylist 原文）

实读：`work/s9port/open/deep_record_fill.md`（§〇/§二/§四/§八）、`work/s9port/open/deep_instance_base.md`（§〇/§二/§二.1）、
`work/s9port/open/deep_s9_submit.md`（§〇/§六/§七）、`analysis/534-60pPDAF底层逻辑全链与最早断点-20261210.md`（§九/§十/§十一）、
`analysis/529-60pPDAF三层补丁改动单-20261209.md`（§41.2/§43.1/§45，经前两份报告转引）。

| 症状/地址 | 历史结论 | 已证伪? | 与本例异同 |
|---|---|---|---|
| `[ctx+0x318]` 写者=一族“req+0x40 拷贝”，主写点 `0xDCA3B0`，ctx=`0x1_17CDA6F8+ch*0xA18` | deep_instance_base §〇-1/§二（◆） | 未证伪；本轮逐指令复核 + 补“req 本体是 End 栈描述符” | 同址；本轮把“req 来源”从 ○ 收紧到 ◆（End 自建自投） |
| `req` 生产者未闭环（调用者 `0xDE7334/0xDE94C8` 用 `x1=[sp+0x60]`） | deep_instance_base §七-1（○） | **本轮部分闭环**：req 由 End 经 `0x1DA33350` 投递、`0x1DA338C0` 取回；通道号由 End 内 `0x1D82B130(type,&id)`+`0x1DA34F40(id,&buf,0)` 取得 | 同题；剩余 ○=type→channel 映射表内容、投递是否同步 |
| `[ctx+0x318]` = Begin 池记录（5 池、0x22B8、memcpy 0xD20） | g4_instance §①/§④、534 §九.1（◆） | 未证伪 | 同题；本轮补“End 释放标志 + 分发 memset 窗口”两个竞态面 |
| 8 个 Begin 提交点仅 `0x89C0E0` 调构建者；5 条 Begin↔End 周期不填 pas | deep_record_fill §〇-4、deep_s9_submit §〇-5（◆） | 未证伪 | 同题；记录消费侧与提交侧解耦：消费者只认 req+0x40 指针 |
| S9 同构：S9 写点 `0xDF450C`、ctx 槽 0x13B8、End `0xD5EA90` | deep_instance_base §二、deep_s9_submit §〇-1（◆） | 未证伪 | 同题；本轮补 S9 End `+0x40` 存储点 `0xD5F808` 与分派器入口 `0xDF4050` 两条调用者 |
| 60p 最早断点=请求层 `P+0xE64=0` | 534 §一/§八（◆） | 未证伪 | 与本轮不冲突：记录消费层两机同构，不能解释差异 |

---

## 二、`req+0x40` 语义与生命周期（S5，◆ 逐指令）

### 2.1 End 入口与“记录找回”
```
End thunk file 0x8CB210:  x0=x1; x1=x2; x2=x3; bl End(0x1D775920); 返回后解锁（0x1CA369AC）
End (ISP_EndCapturingFrame) file 0xD3F920:
  0xD3F924 x20=x0(捕获请求描述符)   0xD3F934 x23=x1(outblock=调用者输出块)   0xD3F938 x21=x2(begin_in/几何块)
  0xD3F93C bl 0x1D829A40            ; 前置条件（tst w0,#0xff 失败即早退）
  0xD3F974 ldr x1,[x21,#8]; cbz     ; begin_in 源指针必须非空
  0xD3F97C ldr w5,[x20,#4]; cbz     ; 该请求必须有 process_id
  0xD3FA10 ubfx x24,w22,#0x10,#4    ; 池内序号 = (process_id>>16)&0xF
  0xD3FA14 ubfx w22,w22,#0x14,#8    ; 类型 = (process_id>>20)&0xFF → 选 5 池之一
  0xD3FA74 / 0xD3FE94 / 0xD3FF64 umaddl x24,w24,#0x22B8,xpool   ; ★记录指针
```
### 2.2 交付描述符 `req` 的构建（0x200 B）
```
0xD3FA78 add x1,sp,#0x6c; 0xD3FA7C w0=w22; 0xD3FA80 bl 0x1D82B130   ; 类型 → [sp+0x6c]=通道/队列号（0..0xA）
0xD3FF6C w2=0; 0xD3FF70 x1=sp+0x70; 0xD3FF74 w0=[sp+0x6c]; 0xD3FF78 bl 0x1DA34F40 ; 分配 0x200 B 消息缓冲 → [sp+0x70]=req
0xD40648 w2=#0x200; 0xD4065C x0=req; 0xD40664 bl 0x1CA3625C        ; memset(req,0,0x200)
0xD40650 add x19,x24,#0xC98        ; x19=记录 pas[0]（End 随后据此循环读 4 路 pas）
0xD40668 add x28,x24,#0xCC8        ; 4×0xC 终点
0xD4066C ldr x1,req
0xD40670 str w22,[req+0x10]        ; 请求类型
0xD40674/78 [req+0x14]=[x20+4]     ; process_id
0xD4067C stp x20,x23,[req+0x30]    ; +0x30=捕获请求描述符, +0x38=outblock
0xD40680 str x24,[req+0x40]        ; ★★ 记录指针
0xD40684..(重复模式) [req+0x48/0x50/0x58/0x60/.../0x1B8/0x1C0] = 记录内子块指针（若该子块长度字段[w]!=0，否则 0）
0xD40A18 [req+0x1F0]=记录+0x22B0    ; 记录占用标志地址
0xD40A04 ldp x2,x3,[x21]; [req+0x1C8]=begin_in 头 16 B
0xD40A38/40 [x23]=[x20], [x23+4]=[x20+4]   ; 回写 request_id/process_id 给调用者 outblock
```
### 2.3 投递 / 释放 / 通道归还（顺序关键）
```
0xD40A48 w0=#0; 0xD40A4C bl 0x1DA33350(w0=0, x1=req)   ; ◇ 投递（同族 22 个调用点；w0 允许 0..0x11）
0xD40A58..0xD40D1C  w19=返回值 1..0x34 的错误码分支（成功路径落到 0xD40D20）
0xD40D20 strb wzr,[x24,#0x22B0]                         ; ★记录槽占用位清 0 ⇒ 对下一次 Begin 立即可复用
0xD40D24/28 w0=[sp+0x6c], x1=req; 0xD40D2C bl 0x1DA354C0 ; ◇ 归还通道缓冲（该函数 w0 允许 0..0xA，与 [sp+0x6c] 的通道范围一致）
```
> **◇ 投递是否“同步等消费者取走”未闭环**（`0x1DA33350` 内部：`0x1CA3782C` 取时间戳写 `req+8` → 表 `[0x1DA33878]` → `0x1CA373B4`）。
> 若同步，则记录释放发生在消费者已把指针拷进 `ctx+0x318` 之后，风险只落在“StatPas 晚读”；若异步，则连 `req+0x40` 指针都可能先被复用。
> **两种情形都必须用 L0 的 `[ctx+0x318]+0x22B0` 采样区分**（见 §五/§六）。

---

## 三、Begin→End→0xDC9F00→StatPas 时序图

```
[视频捕获任务 / CPU-A]                          [统计消费任务 / CPU-B]                 [CE / StatPas / 其它核]
Begin(plan)                                      get(channel=1|2, &msg, -1)
  pool slot: flag==0 → 取槽; flag=1              0x1DA338C0（等待并取回消息）
  memset(rec,0,0x22B8)                           req = msg (0x200 B)
  memcpy(rec,plan,0xD20)  ← pas=1 在此带入       ┌──────────────────────────────────────┐
  outblock=[request_id,process_id]                │ 分派器 0xDC9F00(ch, req)             │
        │                                         │  ctx = 0x1_17CDA6F8 + ch*0xA18       │
        ▼（RTOS/CE 处理完一帧）                  │  memset(ctx,0,0xA18)   ← 风险B 窗口  │
End(rec 找回: process_id → pool+idx*0x22B8)      │  ctx+0   = [req+0x30]+4 = process_id │
  req = alloc 0x200; memset                       │  ctx+0x318 = [req+0x40]  ← 记录指针  │──→ Isp_common_StatPas(0xCEEE80)
  req+0x30/0x38/0x40=rec/0x48…=rec 子块            │  ctx+0x320 = [req+0x48]              │     门: [ctx+0x318]+0xC98/CA4 全非0
  0x1DA33350 投递(req)                            │  ctx+0x3A0 = [req+0xC8] …            │     否则 ret0，CE 一个寄存器不碰
  strb wzr,[rec+0x22B0]  ← 风险A: rec 可复用       └──────────────────────────────────────┘
  0x1DA354C0 归还缓冲                                    （下一事件再 memset+覆盖 → 风险B/A 叠加）
        │
        └─ 下一帧 Begin：同池循环找 flag==0 的槽 → 可能命中上一条 rec 同一槽（memset+memcpy 重写）
```
- 通道与 ctx 关系（◆）：分派器只有两个调用者，`ch` 分别 = 0 / 1；`ctx` 数组 = `0x1_17CDA6F8 + ch*0xA18`（只 2 槽被它写）。
- 消费者读点（◆ 前报）：`Isp_common_StatPas` file `0xCEEE80`，`0xCEEFE4` 处读 `[x25+0x318]`，门 = 4 路 pas 全非 0。
- 6 个 `[x,#0x318]` 写点里只有 `0xDCA3B0` 写这块“每路 ctx 数组”；其余 `0xD803F0/0xD86080/0xD90018/0xDA7E8C/0xDA8CC4`
  写的是各自 **不同的 ctx 对象**（前报 deep_instance_base §二 表），不参与 StatPas 的 `[ctx+0x318]` 覆盖域（◇）。

---

## 四、多通道 / 多实例竞争分析

| 竞争面 | 事实（file） | 后果 | 判据可区分 |
|---|---|---|---|
| 通道 0/1 各自 ctx | 分派器 `0xDCA374–0x384` 计算 `ctx=base+ch*0xA18`；两调用者 `0xDE7334(ch=0)`/`0xDE94C8(ch=1)` | 同通道内**最后一个事件赢**；不同通道互不覆盖 | 采 `ctx+0x318` 与 `ctx+0`(process_id) 随时间序列 |
| ctx 整体 memset | `0xDCA398 bl 0x1CA3625C`（memset 0xA18） | 采到 0 可能是“窗口内”而非“无记录” | 加采 `ctx+0`/`ctx+8` 判是否刚 memset |
| 记录槽释放 | End `0xD40D20 strb wzr,[rec+0x22B0]`；Begin 分配器 `0xD3B3B8/0xD3B410` 找 `flag==0` | rec 内容可被下一帧覆盖（pas 值同→对门无影响，其它字段不可信） | 采 `[ctx+0x318]+0x22B0`：=1 仍占用 ⇒ 内容可信；=0 ⇒ 已被释放/可能复用 |
| 5 个记录池 | Begin 按命令号选池（`0xD3F860/868/870/878/880` 字面量）；End 按类型位选池（`0xD3FA74/0xD3FE94/0xD3FF64`） | 跨请求类型不会串槽（still 不会覆盖视频记录的槽） | 采 `[ctx+0x318]` 指针落在哪个池区间 |
| 实例族判别 | 记录 `+0xB64`=0（栈 plan 拷贝）vs =2（静态模板 B/sen 族，前报 529 §45.1/§52 疑点） | 若 `[ctx+0x318]+0xB64=2` ⇒ 消费者读的不是 8 条栈 plan 记录 | 采 `[ctx+0x318]+0xB64` |

**视频 vs still（◆ 结构层面）：**
- 视频唯一 Begin 路径 `0x89C0E0`@`0x89C558`，调构建者 ⇒ plan `+0xC98=1`；still 路径（`0x8B3840/0x8B6160/0x8B6D60`）plan pas=0（deep_record_fill §四）。
- 两条路径的 End 都走同一 End thunk `0x8CB210`（视频经 End-only 小函数 `0x89AF30`：调用点 `0x89E4C4` 与电影派发 `0x93A2A0`），
  ⇒ 都会产出 `req+0x40=记录` 并投递；**是否进同一通道**由 End 内 `0x1D82B130(type)→[sp+0x6c]` 的类型→通道映射决定（○ 表内容未解）。
- 因此“60p 消费者读到 still 记录（pas=0）”在结构上**可能**，但需两个条件同时成立：①still 类型映射到与视频同一 ch；②两次事件之间 StatPas 恰好读。
  纯视频录制期间通道内只有视频事件 ⇒ 读到的应是 pas=1 的视频记录。

---

## 五、S9 对照

| 环节 | S5 | S9 | 判 |
|---|---|---|---|
| End 记录指针入 req | `0xD40680 str x24,[x1,#0x40]`（前 `0xD4067C stp x20,x23,[x1,#0x30]`、`0xD40670 str w22,[x1,#0x10]`） | **`0xD5F808 str x24,[x1,#0x40]`**（前 `0xD5F804 stp x20,x23,[x1,#0x30]`、`0xD5F7F8 str w22,[x1,#0x10]`） | ◆ 逐指令同构 |
| 分派器 | `0xDC9F00`，ctx=`0x1_17CDA6F8+ch*0xA18`，`0xDCA3B0` 写 `+0x318` | **`0xDF4050`**（`0xDF44D0 mov x0,#0x13B8; mul; 0xDF44DC/0xDF44E0 ldr base=[lit 0xE14520=0x1_17AF4AC0]; add`；`memset 0x13B8`）；**`0xDF450C` 写 `+0x318`，src `0xDF4508 [req+0x40]`** | ◆ 同构 |
| 消费侧调用者 | 2 条：`0xDE7334`(ch=0)/`0xDE94C8`(ch=1) | 2 条：`0xE15AEC`(ch=0)/`0xE17D10`(ch=1)（BL 到 `0xDF4050`，返回后 `x1=[sp+0x60]`） | ◆ 同构 |
| 记录尺寸/布局 | 0x22B8；pas@+0xC98 | 0x22C8；memcpy 0xD20 同偏移 ⇒ pas 仍 @+0xC98 | ◆（前报复核） |
| Begin 建 pas | `0x89C0E0` 调构建者 → 1 | `0x8C51A0`@`0x8C5630` 调构建者 → 1 | ◆（deep_s9_submit §〇-3） |

**解释 S9 60p 能拿到 pas=1**：S9 与 S5 在“记录构建→交付→消费”三层完全同构；视频记录在两机都被构建者写成 pas=1，
消费者按 `[ctx+0x318]+0xC98` 读到的也就是该记录。⇒ **S9 与 S5 的 60p 差异不在这条链**；
与 534/deep_s9_submit 的结论一致：差异在请求层 enable 字段（S5 `P+0xE64=0` / S9 `+0xD6C=0` 结构差 0xF8）与 CE 调度。
本链的竞争只影响“读到哪一帧/是否已释放”，不改变“视频记录 pas=1”这一事实。

---

## 六、判定与只读采样建议（上机前必须另过六道门）

### 6.1 判定
1. **同一条？是。** 指针身份链唯一：Begin 记录 → End 按 process_id 找回 → `req+0x40` → 分派器 → `ctx+0x318` → StatPas。单写者、无二跳。
2. **绑定可靠？指针可靠、内容/时序不可靠。** 记录槽在 End 即释放（`0xD40D20`）、ctx 每事件 memset+覆盖（`0xDCA398`/`0xDCA3B0`）、
   通道可被同 ch 的其它类型事件覆盖（○ 待 L0）。
3. **60p 失败是否记录层造成？** 结构上不是（视频记录 pas=1、两机同构）；与 534“最早断点在请求层”一致。若 L0 采到
   `[ctx+0x318]+0xC98=0`，优先怀疑“读到 still/其它实例或已 memset 窗口”，而不是“构建者没填”。

### 6.2 采样包（录制中采样；cave/hook 只能选“原始全零+从未执行”区，按 ROADMAP 台账）
- **P0 身份**：`ctx = 0x4_17CDA6F8 + ch*0xA18`；采 `ctx+0x318`（记录 PA）、`ctx+0`（process_id）、`ctx+8`（PD 帧号）。
- **P1 生命周期**：记录 `+0x22B0`（占位标志）、`+0xC98/+0xCA4`（pas 门）、`+0xB64`（实例族：0=栈 plan / 2=模板族）。
- **P2 来源**：Begin thunk `0x8CB110` 命中 LR（8 提交点之一）与 End thunk `0x8CB210` 命中 LR（6 调用者之一）+ 计数；
  **Begin/End 是否同帧配对** 是“绑定可靠”的最强判据。
- **P3 消费**：`Isp_common_StatPas`（`0xCEEE80`）入口 `x25` 与 `[x25+0x318]`、`[x25+0x318]+0xC98`；与 P0 同一时间窗对照。
- **判据三分法**：`ctx+8` 恒定 ⇒ 没触发（CE 未产数）；`ctx+0x318` 有效且记录 `+0xC98=1` 但 StatPas 未继续 ⇒ 触发未生效（下游）；
  `ctx+0x318` 在事件后变为 0/换指针 ⇒ 生效被清（memset/覆盖/释放，见 §四）。
- **对照**：同包 30p（预期门通过）验证观测链本身；S9 同结构采样做跨机对照。
- 禁止：事后读 DRAM 全局量；硬置 `[ctx+0x318]+0xC98=1`；改消费者函数（denylist 精神）。

---

## 七、未闭环（○）

1. **`0x1D82B130(type)→[sp+0x6c]` 的类型→通道映射表内容**：决定视频/still 是否共用 ch 1/2（决定风险 C 是否成立）。
2. **`0x1DA33350` 投递是否与消费同步**（同步 ⇒ 指针在释放前已拷贝；异步 ⇒ 见 §二.3 两种情形）。
3. **`0x1DA34F40` / `0x1DA354C0` 的通道语义**（分配/归还消息缓冲的精确语义仅 ◇）。
4. `[ctx+0x318]` 同族 6 写点中 `0xD803F0/0xD86080/0xD90018/0xDA7E8C/0xDA8CC4` 的 ctx 对象身份（前报已表，◇ 未逐指令核对其 base 与 `0xA18` 槽）。
5. 消费者（StatPas）相对分派器的运行核/时序（是否可能在 memset 窗口内读）。

---

## 八、可复跑（只读）
```bash
source work/mac/env.sh; cd "$LUMIX_ROOT"
# 全镜像 0x318 字段访问/ctx 基址字面量 xref（S5/S9）：43 个 STRx@0x318 / 48 个 ADD#0x318 / 基址 lit 0xDE6DA0 引用
.venv-mac/bin/python work/s9port/open/deep_record_consume_art/scan318.py s5
.venv-mac/bin/python work/s9port/open/deep_record_consume_art/scan318.py s9
# 任意 file 区间反汇编
.venv-mac/bin/python work/s9port/open/deep_record_consume_art/dump.py s5 0xD3F920:40 0xDCA360:48
.venv-mac/bin/python work/s9port/open/deep_record_consume_art/dump.py s9 0xDF43F0:80
```
**边界声明**：纯离线静态分析；未上机、未跑模拟器、未写任何字节、未调用 `lumix_test_gate`（无上机动作）。
所有运行期数值均引用 529/534 的历史记录并标注来源，不是本轮新实验；本轮新结论全部为 file 偏移指令直读（◆）或明确标注 ◇/○。

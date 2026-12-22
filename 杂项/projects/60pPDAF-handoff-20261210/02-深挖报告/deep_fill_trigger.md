# deep-fill-trigger · 60p 录制中 fill 描述符写入（thunk `0x8CB1B0` → 实现 `0xD4BB90`）的触发条件、门控链与间歇性解释

> 子代理 `deep-fill-trigger`，2026-12-10 17:55–18:2x（时间盒 50 min），**纯离线**（禁相机/USB/模拟器/真机）：
> 复读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`，**file = VA − 基址**，
> **PA = VA + `0x3_00000000` = `0x4_1CA36000` + file**）、既有报告（`deep_s9_descriptor`、`deep_video_record_source`、
> `deep_ce_command`、`deep_dispatcher_map`，以及 `analysis/537/538/539`）。**未连相机、未碰 USB、未跑模拟器、未写任何字节。**
> 等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 本报告所有"可复跑"地址均为纯离线反汇编可复核。

---

## 〇、结论先行（给 lead，10 条）

1. **★ fill 块（`0x89E8BC`）的唯一入口 = 门 B：`0x89D458 cbnz w1`**，而 `w1 = OR(ctx+0x3C..0x3F)`。
   全 monitor（`0x89C0E0`，0x31C0 B，至 `0x89F2A0`）内 **只有这一条分支** 能进入 fill 块（全镜像分支目标扫描：命中 `0x89E8BC` 的仅此 1 条）。(◆)
2. **★ `ctx+0x3C..0x3F` 在 VdOut 视频链上只有一个写者 = 派发器的 eep 标志站（`0x89F8A0–0x89F8AC`），
   它被 `0x89F834 cbz ctx+0x30` 门住；而 `ctx+0x30 = request[0]`，4 个 VdOut 请求构造器全部显式清 0。**
   ⇒ **不装 E1（`0x89F834 cbz→NOP`）时，eep 站恒被跳过，`0x89FD00` 分支把 `ctx+0x37..0x45` 整块清零，
   `ctx+0x3C..0x3F=0` ⇒ 门 B 恒假 ⇒ fill 块静态不可达。这是"大多数轮 0 次"的决定性原因。** (◆ 代码/字节；与真机 v6.1/v6.2 观测一致)
3. **★ E1 是 fill 路径的必要条件（在 request[0]=0 的现状代码下），链完整为：**
   `E1(0x89F834)` → eep 站执行（`0x89F84C ldrh eep+0x188D8`）→ `ctx+0x3C..0x3F=!bit13=1`（`0x89F8A0/8A4/8A8/8AC`）
   → monitor 入口 `x19=ctx`（`0x89FDDC/0x8A0294/0x8A02E0` 传 `sp+0x158`）→ 门 B `0x89D43C..0x89D458` → `0x89E8BC` fill 块
   → builder `0x8CBDA0`(@`0x89E8E0`) 填 msg → thunk `0x8CB1B0`(@`0x89E92C`) → `0xD4BB90` `memcpy(record+0x1C68,msg,0x120)`。 (◆)
4. **★ 第二道门 G2（本次新定位，解释审计 A6 的矛盾）**：monitor 在 `0x89C438` 无条件调用 `0x89B050(desc=sp+0x358, ctx=x19)`，
   对 i=0..3：若 `ctx+0x3C+i≠0` 且本地 `desc[i]==0` ⇒ **清 `ctx+0x3C+i`**。
   desc 缓冲由 `0x89B560`（`0x89C34C` 调用）构建、其中 4 字节由 `0x7F26F0`(@`0x89B818`, x1=desc) 写。
   ⇒ **E1 只把 ctx 标志设 1 还不够；若 h1v3/SDM 描述符门（537 §9.2：SDM `+0x8E=1`）没开，G2 会在 monitor 内把它们清零，
   fill 块仍不可达**。这正解释了 `analysis/538` §A6 记录的"v5.4 split SDM h1v3 + E1 ALL PASS 但 plan+0xC98 仍 0"：
   该轮 h1v3 是字段级（漏 `+0x8E`）⇒ G2 清 pas ⇒ plan=0 且 fill=0；v5.6/5.7 的"完整 h1v3（含 `+0x8E=1`）+E1"两门都开 ⇒ fill 命中。(◆ 调用/清写；desc 字节来源映射 ◇)
5. **★ fill 实现 `0xD4BB90` 内部还有 5 道数据门**（门 B 通过 ≠ 一定 memcpy）：
   null 检查（`0xD4BBC0–0xD4BBCC`）、全局使能位 `[[0x1D782078]] u16 &0x1000`（`0xD4BBD4–0xD4BBD8`，失败走错误分支 `0xD4BD00`）、
   `[x20+8]≠0`（`0xD4BBDC`）、**`msg+4≠0`（`0xD4BBE4–0xD4BBE8`）**、`msg+0xC!=0 或 msg+0x28==msg+0x40`（`0xD4BBEC–0xD4BC00`），
   之后按 `msg+4` 的 type/idx 分派到 3 槽/2 槽池，最后 `0xD4BCCC memcpy`。 (◆)
6. **★ 无帧计数/首帧/capture_seq 数值门**：fill 路径上唯一的"计数"是 `w2 = ctx+0x3C..0x3F 中非零字节个数(0..4)`（`0x89D318–0x89D33C`），
   门 B 是布尔。**没有任何 frame_idx/seq/first-frame 比较**；间歇性不是"只在前 N 帧"。(◆ 扫描)
7. **间歇性 = 三层布尔门叠加**：
   - L0（决定性）：本轮补丁有无 E1；无 E1 ⇒ 0（v6.1/v6.2 实测吻合）。
   - L1：E1 在场时 G2 是否清 pas（取决于 h1v3 完整 payload / SDM `+0x8E`；完整则不清）。
   - L2：monitor 被调用的时机——派发器只在 `request[8]`∈{0x64,0x66,0x67,0x68} 的 VdOut 阶段调用 monitor
     （3 个调用点 `0x89FDE0/0x8A0298/0x8A02E4`；0x65/0x69 走别的路径），请求驱动、非逐帧 ⇒ 21–293 次/30s 量级由该阶段请求频率决定。
   - L3：fill 函数内部数据门（v5.6：thunk 入口 21 次但 memcpy 0 次 = L3 拒绝；v5.7：memcpy 119 次 = L3 通过）。
8. **第二调用点/等价路径（任务 3 答案）**：`0x8CB1B0` 全镜像仅 **2 个调用点**：
   `0x89E92C`（视频 capture monitor，60p 走这条）与 `0x8B4980`（静照 `0x8B3840` 内，builder @`0x8B4924`）。
   另有同族 set-block thunk（`0x8CB1A0/1C0/1D0/200`）在 monitor 其它块内被调用，写 record 的**其它**偏移（不是 `+0x1C68`），不构成本字段等价路径。 (◆)
9. **可验证判据（下一探针只读采样）**：`eep bit13`、monitor 入口的 `ctx+0x30/0x36..0x45`、门 B 通过/跳过计数、fill 块入口计数、
   **固定全局 msg 缓冲 `VA 0x1_16EA62D8`（PA `0x4_16EA62D8`）的 `+4/+0xC/+0x28/+0x40`**、以及 fill 实现的 memcpy 计数。
   判读表见 §七。 (◆ 地址；◇ 判据)
10. **操作建议**：下一轮**恢复 E1**（`0x89F834: 60260034 → 1f2003d5`）且**保留完整 h1v3 payload（SDM10 `+0x8E=1`）**；
    先用一个 stock `+0x8E=1` 的模式（SDM1 30p 全幅 eSM34 / SDM4 / SDM21 / SDM22，537 §9.1）做 **E1-only 正对照**，
    预期 fill 块计数 >0；再切 h1v3 60p 正式测。E1 改变全部 eep 派发标志（副作用面大），必须单变量。见 §八。

---

## 一、控制流图：从 monitor 入口到 fill 块（◆ 逐指令）

函数边界（file）：`0x89C0E0`（capture monitor，`mov x16,#0x1650; sub sp,sp,x16`）→ 下一个函数 `0x89F2A0`（VdOut 派发器）。
fill 块在 monitor 尾部：

```
0x89C0E0  capture_seq_monitor(x0=ctx, x1=outbuf)              ; x19 = ctx
  │  prologue 读 [ctx+0xC8]/[ctx+0x20]/[ctx+0x1620]...
  │  ...（0x89C0E0–0x89C1E0：状态读取/早退门；0x89C194–0x89C558：plan 构建 + Begin thunk 0x8CB110）
  │  ★ 本路径先后经过 G2：0x89C438 bl 0x89B050(desc=sp+0x358, ctx)   ; 可能清 ctx+0x3C..0x3F
  │  ...（0x89C558 之后的状态机：Begin 结果门、0x89D194 处理、0x89D1xx 若干动态门）
  ▼
0x89D298/0x89D2A0/0x89D2A8   ldrb ctx+0x34 / +0x36 / +0x37；置零门
  └ (全零路径) → 0x89D300
0x89D300  add x22,x19,#0x3C           ; 扫描起点 = ctx+0x3C
0x89D304  add x0,x23,#0x88 ; x4=x23+0x98
0x89D318  ldrb w3,[x1]; cbz → ...     ; 4 次循环：w2 = ctx+0x3C..0x3F 非零个数；w26 = Σ[x23+0x88..]
0x89D344  str x0,[sp,#0xB8]           ; 扫描终点 = ctx+0x40（在上一步 x0=x19+0x40）
0x89D348  cbnz w2 → 0x89ECF0          ; ★ w2≠0：逐 pas 标志处理块（x24=ctx+0x238,x27=ctx+0x240;
  │                                    ;   循环对每个非零 ctx+0x3C.. 调 0x89AD40；结束后 b 0x89D34C）
  ▼ (w2==0 直接 / w2≠0 处理完都回到)
0x89D34C..0x89D368  ctx+0x40/0x41/0x42/0x43 → 0x89ECBC/0x89EC88/0x89EC54/0x89E67C（各自 b 回 0x89D354/35C/364/36C）
0x89D36C..0x89D3C0  x27=全局页 0x1_1D2D5000；x23=[sp+0xF8]；zero 全局 ctx 0x9D8 B
0x89D3C4..0x89D3F8  ctx+0x31/0x32/0x34/0x36/0x37/0x3A → 0x89E53C/0x89EBD4/0x89EB44/0x89EAC8/0x89EA04/0x89E934（全部 b 回链的后继点）
0x89D3FC  ldrb w0,[x19,#0x3B]; cbz → 0x89D43C        ; ★ ctx+0x3B==0 直接去门 B
0x89D404  door A：ldr x0,[x20,#0x198]；+0x18000+0x854 读 u16（模式值）
           ==1 → 0x89D430; ==2 → 0x89D43C; 其它 → 0x89AD70(ctx+0xC8) 结果非零→0x89D430，零→0x89D43C
           0x89D430 读 [sp+0x1D0]/[sp+0x1D4] 调 0x34A770，fallthrough 0x89D43C
0x89D43C  mov w1,#0; ldr x2,[sp,#0xB8]（=ctx+0x40）
0x89D444  ldrb w0,[x22],#1; cmp w0,#0; csel w1,w1,w0,eq; cmp x22,x2; b.ne 0x89D444
0x89D458  cbnz w1 → 0x89E8BC        ★★ 门 B：ctx+0x3C..0x3F 任一非零 → fill 块
0x89D45C  ldrb w0,[x19,#0x40]        ; 门 B 假 → 继续 ctx+0x40.. 的其它 set-block 块
          │
0x89E8BC  ldr x22,[x27,#0x1F0]      ; *(全局页+0x1F0) = 静态指针 VA 0x1_16EA5CF0
0x89E8C0  add x22,x22,#0x5E8        ; ★ msg 缓冲 = VA 0x1_16EA62D8（固定全局，真机 v5.6/v5.9 实测同值）
0x89E8E0  bl 0x8CBDA0               ; builder(msg=x6, req=sp+0x1D0, mode=[x19+2], cfg=sp+0x358, x4=[x19+0x238])
0x89E920  ldr x0,[sp,#0xB0]; add x1,x0,#0x190
0x89E92C  bl 0x8CB1B0               ; ★ fill thunk（记录 +0x1C68 描述符）
0x89E930  b 0x89D45C                ; 回收 → 继续 ctx+0x40.. 的块
```

- monitor 内读 `ctx+0x30..0x48` 的全部指令（E1 影响的派发标志在此消费）：
  `0x89C574/0x89CE60/0x89D118/0x89D550/0x89D5D0/0x89E2F0/0x89E474`（+0x30）；
  `0x89C8D0/0x89D210/0x89D26C/0x89D2C8/0x89D3C4/0x89F038`（+0x31）；`0x89D208/0x89D2D4/0x89D3D4/0x89E410`（+0x32）；
  `0x89C8D4/0x89D298/0x89D3DC/0x89EDA4`（+0x34）；`0x89D2A0/0x89D3E4/0x89ED50`（+0x36）；
  `0x89C8DC/0x89D2A8/0x89D2E0/0x89D3EC`（+0x37）；`0x89D3F4`（+0x3A）；`0x89D3FC`（+0x3B）；
  `0x89D34C/0x89D45C/0x89ECD0/0x89EAC0`（+0x40）；`0x89D354/0x89D464/0x89EC9C`（+0x41）；
  `0x89D35C/0x89D46C/0x89EC68`（+0x42）；`0x89D364/0x89D474/0x89E690`（+0x43）；
  `0x89D47C`（+0x44）；`0x89D4C0`（+0x45）；`0x89E9F4/0x89EAB8`（+0x48 指针）。
  其中 **+0x3C..+0x3F 只经门 B 的 `x22=x19+0x3C` 扫描消费**（`0x89D300/0x89D444`），monitor 内**没有**任何对 `[ctx+0x3C..0x47]` 的写（全函数扫描）。 (◆)

---

## 二、门控表（地址 / 条件 / 变量来源）

| # | 位置（file/PA） | 指令 | 条件（跳/不跳） | 变量来源 |
|---|---|---|---|---|
| D0 | `0x89F4B4` / `0x4_1D2D54B4` | `strb w2,[sp+0x188]` | `ctx+0x30 = request[0]`（4 个 VdOut 构造器 `0x4EBE88/0x4EC1EC/0x84C4F8/0x84E2F4` 全 `strb wzr` 清 0） | request 栈对象 |
| D1 | `0x89F834` / `0x4_1D2D5834` | `cbz w0, 0x89FD00`（`60260034`） | `ctx+0x30==0` ⇒ 跳过 eep 标志站；**E1 把它 NOP** | 同上 |
| D2 | `0x89F89C–0x89F8AC` / `0x4_1D2D589C..58AC` | `eor/ubfx/strb` | `ctx+0x3C..0x3F = !(u16[eep+0x188D8].bit13)`；官方 eep `0x0713` ⇒ 4 字节全 1 | eep 基址 = `[file 0x8A0430]` = VA `0x1_0F870000`；+0x188D8 = VA `0x1_0F8888D8` / PA `0x4_0F8888D8` |
| D3 | `0x89FD00–0x89FD28` / `0x4_1D2D5D00..5D28` | `strb/stur` | skip 分支显式清 `ctx+0x37..0x45`（含 0x3C..0x3F）；这是"无 E1 必 0"的落点 | — |
| D4 | `0x89C438` / `0x4_1D2D2438` | `bl 0x89B050(desc=sp+0x358, x1=ctx)` | **G2**：i=0..3，`ctx+0x3C+i≠0 && desc[i]==0 ⇒ ctx+0x3C+i=0`（`0x89B050–0x89B0C0`） | desc 由 `0x89B560`(0x89C34C) 构建；4 字节由 `0x7F26F0`(0x89B818, x1=sp+0x358) 写；◇ 对应 h1v3 SDM `+0x8E`（537 §9.2） |
| C1 | `0x89D300–0x89D33C` / `0x4_1D2D3300..333C` | 4 次 `ldrb [x1]` | `w2 = #(ctx+0x3C..0x3F ≠ 0)`；`w2≠0 → 0x89ECF0`（逐 pas 处理，`0x89AD40`） | ctx 栈（派发器 `sp+0x158`） |
| C2 | `0x89D3FC` / `0x4_1D2D33FC` | `ldrb w0,[x19,#0x3B]` | `ctx+0x3B==0` → 直接门 B；≠0 → 门 A（全路径最终都到门 B） | ctx+0x3B = `!eep+0x188D8.bit12`（E1 站 `0x89F8F0`） |
| C3 | `0x89D404–0x89D42C` / `0x4_1D2D3404..342C` | `ldrh [ptr+0x18854]` | 模式 u16==1/2 或 `0x89AD70(ctx+0xC8)` 结果；**不影响最终到门 B** | 指针槽 `[file 0x89F198]`=VA `0x1_0F870000`；+0x18854 = PA `0x4_0F888854` |
| **B** | **`0x89D444–0x89D458`** / `0x4_1D2D3444..3458` | **`cbnz w1, 0x89E8BC`** | **`w1 = OR(ctx+0x3C..0x3F)`；非零 ⇒ 进 fill 块；零 ⇒ 跳过（`0x89D45C`）** | D2 写入、D4 可能清 |
| F1 | `0xD4BBC0–0xD4BBD8` | cmp/ccmp/ldrh | `x19(msg),x20,x21` 非空；`(u16[*x23]) & 0x1000`（全局）必须非零，否则错误分支 `0xD4BD00` | x23 = `[全局 0x1D782078]`（PA `0x4_1D782078`）→ 指针 → u16 |
| F2 | `0xD4BBDC` | `ldr x1,[x20,#8]; cbz` | `[x20+8]≠0`，否则错误分支 `0xD4BD00` | x20 = 池指针（`0x89E91C` 计算：`[0x1D782200区]` 池 + w21*0xC0 + 0x60） |
| F3 | `0xD4BBE4` | `ldr w5,[x19,#4]; cbz w5,0xD4BD80` | **`msg+4 ≠ 0`**（状态/type 打包字；= builder 从 `req=sp+0x1D0` 的 `[+4]` 拷贝） | `0x8CBDEC/0x8CBDF4`（builder 填 msg+4） |
| F4 | `0xD4BBEC–0xD4BC00` | `ldr w1,[x19,#0xC]; cbnz`；`x2=[msg+0x28]; x1=[msg+0x40]; cmp/b.ne` | `msg+0xC≠0` 跳过比较；否则要求 `msg+0x28==msg+0x40`，不等 → `0xD4BE10` | builder：`msg+0xC..+0x87 ← req+0x28 0x78B`；`msg+0x90 ← x21`；`msg+0x40` 场景字段 |
| F5 | `0xD4BCCC` / `0x4_1D781CCC` | `mov x0,#0x1C68; add; bl memcpy` | type dispatch（`msg+4` bit20..27=type、bit16..19=idx）通过后的最终写 | 池：type3 `[0x1D7820F8]`（idx≤2）、type6 `[0x1D782110]`（idx≤1）；记录大小 `0x22B8` |

---

## 三、E1 → ctx 字段 → 门 → fill：逐条链（回答 lead 的补充线索）

### 3.1 E1 到底改了什么（◆ 字节直读）

`0x89F830: ldrb w0,[sp,#0x188]`（=ctx+0x30）；`0x89F834 cbz w0,0x89FD00`（bytes `60260034`）。

- **真分支（E1 后）** 执行 `0x89F838–0x89F958`：
  - `0x89F83C strb #1,[sp+0x18A]` → `ctx+0x32=1`
  - `0x89F84C ldrh w0,[x23,#0x8D8]`（`x23=[0x8A0430]+0x18000`）→ eep+0x188D8
  - `0x89F860 :ctx+0x36=!bit7`、`0x89F86C :ctx+0x37=(bit1 && w27)`、`0x89F878 :ctx+0x38=!bit8`、
    `0x89F884 :ctx+0x39=!bit9`、`0x89F890 :ctx+0x3A=!bit11`、**`0x89F89C–0x89F8AC :ctx+0x3C..0x3F=!bit13`**、
    `0x89F8B4/8B8 :ctx+0x40/41=bit0`、`0x89F8C4/8CC :ctx+0x42/43=!eep+0x188DB.bit0`、`0x89F8F0 :ctx+0x3B=!bit12`、
    `0x89F91C/934 :ctx+0x44/45` 等。`w27` 在 `0x89F42C mov w27,#0` 或 `0x89FD34 ldrb w27,[request]` 两条路都 = request[0] = 0
    ⇒ **`ctx+0x37` 恒 0**（所以 `0x89D2AC cbz ctx+0x37→0x89D300` 恒通，链入口不被 0x37 挡）。
- **假分支（不装 E1）**：`0x89FD00–0x89FD28` 清 `ctx+0x37..0x45`：`0x89FD0C strb wzr,[sp+0x197]`（ctx+0x3F）、
  `0x89FD28 stur d0(=0),[sp+0x230-0xA1=0x18F]`（ctx+0x37..0x3E），另 `0x89FD00/0x89FD10..0x89FD24` 清 0x32/0x40..0x45。
  ⇒ **ctx+0x3C..0x3F 全 0**。
- 全派发器扫描（`0x89F2A0..0x8A0500`）确认：`ctx+0x3C..0x3F`（sp+0x194..0x197）**只有** `0x89F8A0/8A4/8A8/8AC` 写、
  `0x89FD0C`(0x197)/`0x89FD28`(d0: 0x18F..0x196) 清，**无第三个写者**。 (◆)

### 3.2 三个 monitor 调用点都拿同一份 ctx（◆）

`0x89FDDC/0x89FDE0`（call#1）、`0x8A0294/0x8A0298`（call#2）、`0x8A02E0/0x8A02E4`（call#3）：
`add x0,sp,#0x158; add x1,sp,#0x108; bl 0x89C0E0`。ctx 与 eep 站同属一个派发器栈帧（`sp+0x158`），**E1 站先于三个调用点**执行，
中间无 ctx+0x3C..0x3F 重写 ⇒ 三个入口看到的 pas 标志一致。 (◆)

### 3.3 monitor 内 G2 会再清一次（◆ 调用；◇ 数据语义）

`0x89C320–0x89C34C`：memset `sp+0x358`(0x2D8B) → `bl 0x89B560(ctx, sp+0x118, sp+0x148, sp+0x108, [sp+0xF0], 0, sp+0x358)`
（构建本地 desc，其 4 字节最终由 `0x7F26F0` @`0x89B818` 写，x1=sp+0x358）；
`0x89C430–0x89C438`：`mov x1,x19; add x0,sp,#0x358; bl 0x89B050`。
`0x89B050`：`for i=0..3: if ctx+0x3C+i != 0 && desc[i]==0 → ctx+0x3C+i = 0`。
**CFG 可达性验证：把 `0x89C438` 这条调用从图里拿掉，fill 块（`0x89E8BC`）不可达 ⇒ 所有到 fill 的路径都必经 G2。** (◆)
`desc[0..3]` 的数据来源映射到 h1v3 SDM `+0x8E` 目前是 **◇（引 537 §9.2；本报告未逐字节把 0x7F26F0 内部反完）**。
**效果推论（◇）**：stock h1v3（`+0x8E=0`）⇒ G2 把 E1 设的 pas 清掉 ⇒ fill 块与 plan pas 都 0，正好解释 538 §A6 的矛盾记录。

### 3.4 完整因果链（建议写入 539/538 的下一版）

```
① 4 个 VdOut 构造器清 request[0] ⇒ ctx+0x30=0
② 不装 E1: 0x89F834 跳走 ⇒ 0x89FD00 清 ctx+0x37..0x45 ⇒ ctx+0x3C..3F=0        [决定性门]
   装 E1  : eep 站执行 ⇒ ctx+0x3C..3F=!eep.bit13=1（官方 eep ⇒ 1）
③ monitor 0x89C438 G2=0x89B050：desc[i]==0 的位会被清 ⇒ 需 drive/SDM desc 位≠0
   （537 §9.2：完整 h1v3 payload 的 SDM10 +0x8E=1 ⇒ 不清；字段级 h1v3 漏 +0x8E ⇒ 清）
④ 链 0x89D300 w2=#(标志≠0)、0x89D43C 门 B=OR(标志) ⇒ 非零才进 fill 块 0x89E8BC
⑤ builder 0x8CBDA0 填固定 msg（VA 0x1_16EA62D8）→ thunk 0x8CB1B0 → 0xD4BB90
⑥ 0xD4BB90 内部 5 道数据门（§二 F1–F5）→ memcpy(record_pool[idx]+0x1C68,msg,0x120)
```

---

## 四、fill 实现 `0xD4BB90` 的门（◆ 反汇编）

```
0xD4BB90  prologue: x19=msg(x0), x20=x2, x21=x1
0xD4BBA8  bl 0xDF3A40; tst w0,#0xff; b.eq 0xD4BD6C       ; 前置校验（失败直接返回）
0xD4BBC0  cmp x21,#0; ccmp x20,#0; ccmp x19,#0           ; 三指针非空
0xD4BBC8  x0 = [[0x1D782078] 全局槽]（x23 在 0xD4BBBC 载入）
0xD4BBD0  ldrh w0,[x0]; and w0,#0x1000; b.eq 0xD4BD00    ; ★ 全局 bit12 使能，0 ⇒ 错误分支（计数/日志后返回）
0xD4BBDC  ldr x1,[x20,#8]; cbz 0xD4BD00                  ; [x20+8]==0 ⇒ 错误分支
0xD4BBE4  ldr w5,[x19,#4]; cbz w5,0xD4BD80               ; ★ msg+4==0 ⇒ 错误分支（0xD4BD80，计数器+日志后返回）
0xD4BBEC  ldr w1,[x19,#0xC]; cbnz 0xD4BC04               ; msg+0xC≠0 ⇒ 跳过下一检查
0xD4BBF4  ldr x2,[x19,#0x28]; ldr x1,[x19,#0x40]; cmp; b.ne 0xD4BE10   ; 不等 ⇒ 错误分支（0xD4BE10，计数+日志）
0xD4BC04  ... 按 msg+4 的 type/idx 分派；0xD4BCAC mov w0,#0x22B8（记录大小）
0xD4BCB4  ldr x22,[global 0x1D7820F8]（type3 池）; 0xD4BDFC type6 池 0x1D782110
0xD4BCC4  mov x0,#0x1C68; 0xD4BCC8 add x0,x22,x0; 0xD4BCCC bl memcpy(dest,msg,0x120)
0xD4BCD8  str x21,[x22,#0x2178]（写回句柄）
```
> 与 `deep_s9_descriptor §1.3` 逐条一致；本报告补：**`msg+4` 之上还有全局 bit0x1000 与 [x20+8] 两道更早的门**，
> 且 `msg+0xC/0x28/0x40` 是"或"结构（0xC 非零可短路比较）。
> 真机 v5.6 记录 `u32[msg+4]=0x204502…≠0` 却 memcpy=0（537 §16.3）⇒ 拒绝点必在 F1/F2/F4 之一（建议下一轮逐点采样，§七）。

---

## 五、是否存在第二条 fill 调用路径（任务 3 答案，◆ 全镜像 BL 扫描）

| 目标 | 名称 | 全部调用点（file / 所在函数） |
|---|---|---|
| `0x8CB1B0` | **fill +0x1C68**（`0xD4BB90`） | **`0x89E92C`**（capture monitor `0x89C0E0`，60p 视频走这条）；**`0x8B4980`**（静照 `0x8B3840`，0x1350 B） |
| `0x8CBDA0` | builder（0x120B msg） | `0x89E8E0`（monitor）；`0x8B4924`（still，`0x8B3840`） |
| `0x8CB1A0` | 同族 set-block（`0xD4ABE0`） | `0x89EAC0`、`0x8AD290`、`0x8B4A30`、`0x8B76A8` |
| `0x8CB1C0` | 同族（`0xD4C130`） | `0x89E8B4`（ctx+0x43 块，即 `0x89E6B0` 路径） |
| `0x8CB1D0` | 同族（`0xD4C610`） | `0x89E834`（ctx+0x40 块，即 `0x89E83C` 路径） |
| `0x8CB1E0/1F0` | 同族 | 无调用点 |
| `0x8CB200` | 同族（`0xD4D9C0`） | `0x89D54C`（monitor 后段）、`0x8B46F0` |
| `0x8CB110` | Begin thunk（`0xD3B080`） | 8 处（视频 monitor `0x89C558` 为主） |
| `0x8CB150/160/170/180/190` | 更多 set-block 族 | 见 `0x89CF1C/0x89E51C/0x89E648/0x89EC4C/0x89EBCC/0x89EB3C` 等 |

⇒ **同一函数 `0xD4BB90` 在 60p 视频里只有 `0x89E92C` 一条调用；`0x8B4980` 是静照捕获路径（视频录制时不活跃）。**
monitor 里的其它 set-block 块（`0x89E6B0/0x89E734/0x89E7B8/0x89E83C`）由 `ctx+0x43/0x42/0x41/0x40` 分别触发，
写的是 record 的**其它偏移**（对应 thunk `0x8CB1C0/1D0` 等），**不是 `+0x1C68` 的等价路径**。
不存在其它 BL 直达 `0x8CB1B0`（全镜像 `BL` 扫描（capstone A64，`skipdata=True`，9,040,000 条反汇编记录））。 (◆)

---

## 六、间歇性解释（任务 4）

### 6.1 三个层次

| 层 | 条件 | 缺失时的现象 | 证据 |
|---|---|---|---|
| **L0 补丁集** | 本轮是否有 **E1**（`0x89F834` NOP） | **恒 0**（门 B 输入被 `0x89FD00` 清零，静态不可达） | v6.1/v6.2 =0；v5.6/5.7/5.9 有 E1 且 ≠0（21/119/41） |
| **L1 G2** | h1v3 完整 payload 的 drive/SDM desc 位（SDM `+0x8E=1`）≠0 ⇒ `0x89B050` 不清 `ctx+0x3C..3F` | E1 在场也 0（monitor 内清掉） | 538 §A6 的"E1+ALL PASS 但 plan C98=0"可用此解；537 §9.2 |
| **L2 调用时机** | 派发器按 `request[8]`（=ctx+0x14）分派：0x64/0x66/0x67/0x68 才有 monitor 调用（`0x89F9CC–0x89F9E8`：`cmp #0x66→0x8A025C`、`cmp #0x68→0x8A02C8`、0x67→`0x8A026C`、<0x66→`0x89FD8C`；0x69→其它） | 计数随"这一轮 VdOut 请求里有多少命中阶段"变化 ⇒ 21–293 次/30s 的量级差异（不是逐帧 1800） | 537 §16.3；本报告 §一 |
| **L3 msg 数据门** | `msg+4≠0`、`[x20+8]≠0`、全局 bit0x1000、`msg+0xC/0x28/0x40` | **进 thunk 但 memcpy=0**（v5.6：21 进 / 0 写；v5.7：119 写） | 537 §16.3/§17.1；本报告 §四 |

### 6.2 为什么"大多数轮 0、少数轮 21–293"

- **0 的轮次 = 补丁集里没有 E1（v6.1/v6.2）**：这是确定性 0，不是随机。
- **非 0 的轮次 = E1 + 完整 h1v3，且录制期有足够多的"命中阶段"的 VdOut 请求**；计数随录制时长/操作序列/阶段请求频率变化（21/119/41/293）。
- 同一轮内"fill 块进 vs memcpy 写"还可能被 L3 门分流（v5.6 vs v5.7 的 21/119 差异）。
- **没有帧计数器/首帧条件**：全 fill 路径分支扫描未发现 `frame_idx/seq` 类比较；唯一计数是 pas 标志个数 w2（0..4）。
  若历史轮次出现"某轮 293 次"，优先怀疑该轮录制中 VdOut 命中阶段请求多/录制更久，而非"帧号落窗"。

### 6.3 对"v5.6 21 次入口 / v5.7 119 次 memcpy"的判读

两轮都含 E1 ⇒ 门 B 可过。v5.6 停在 thunk 入口（21 次全被 `0xD4BB90` 内部数据门拒），v5.7 过门写到 memcpy（119 次）。
两者**不能直接比大小**（计数点不同：入口 vs memcpy；且可能录制时长/阶段不同）。要判"本轮 fill 应不应该执行"，
必须用 §七 的只读判据分别看"门 B 是否过"和"L3 数据门是否过"。

---

## 七、下一探针：可验证判据与只读采样地址（任务 4/5）

### 7.1 判据表（先判"该不该执行"，再看计数）

| 判据 | 采样点 | 判读 |
|---|---|---|
| S0 本轮 eep | `u16 @ PA 0x4_0F8888D8`（eep+0x188D8）bit13 | =0（官方 0x0713）⇒ E1 后 pas=1；=1 ⇒ E1 反而给 0（异常轮） |
| S1 E1 是否落效 | `ctx+0x30/0x3C..0x3F`：在 monitor 入口 `0x89C0E0`（PA `0x4_1D2D20E0`）软钩读 `x0`(=ctx) 后读 `x0+0x30`、`x0+0x36..0x45` | ctx+0x30=0（应然）；ctx+0x3C..0x3F 全 1 ⇒ E1+G2 通过；全 0 ⇒ E1 缺/被 G2 清 |
| S2 G2 是否清 | 同 S1，比较 monitor 入口 vs 门 B 前（可选在 `0x89D444` 处读 `x22`/`x19+0x3C..3F`） | 入口=1 而门 B 前=0 ⇒ **G2/h1v3 `+0x8E` 门**（L1） |
| S3 门 B 计数 | 钩 `0x89D458`（分支点，PA `0x4_1D2D3458`）记"走到"次数，另钩 `0x89E8BC`（PA `0x4_1D2D48BC`）记"通过"次数 | 两者都 0 ⇒ 链根本没到（L2）；走到>0 通过=0 ⇒ 标志为 0（L0/L1） |
| S4 fill 块执行 | 钩 `0x89E8BC`（PA `0x4_1D2D48BC`）与 `0x8CB1B0` 入口（PA `0x4_1D3011B0`）计数 | 有计数 ⇒ 门 B 已过 |
| S5 L3 数据门 | 固定 msg 全局 **VA `0x1_16EA62D8` / PA `0x4_16EA62D8`**：读 `u32+0/+4/+8/+0xC`、`u64+0x28/+0x40`；或钩 `0xD4BBE4`(PA `0x4_1D781BE4`)/`0xD4BBEC` 采样 | `+4==0` ⇒ F3 拒；`+0xC==0 且 +0x28≠+0x40` ⇒ F4 拒；`+0x1000 位`（`[[PA 0x4_1D782078]]` 指向 u16 的 bit12）为 0 ⇒ F1 拒 |
| S6 最终写 | 钩 `0xD4BCCC`（memcpy，PA `0x4_1D781CCC`）或读 cmd2 池记录 `VA 0x1_17B74398 + n*0x22B8 + 0x1C6C` | `+0x1C6C≠0` ⇒ 本轮该记录已回填 |

> **注意**：ctx 在派发器栈上（`sp+0x158`），没有固定 PA；只能在 monitor 入口钩里取 `x0` 再读，或用 EL3 桩把 `ctx` 指针+关键字段存到固定洞
> （沿用既有 v3.x/v5.x cave 机制；本报告只给判据，不设计写桩）。
> msg 缓冲是**固定全局**（PA `0x4_16EA62D8`），可直接 `devmem3` 只读采样，无需钩子（记录期间采样即可，注意它是每帧复用的）。

### 7.2 "本轮 fill 条件成立"的一行判据

> **本轮条件成立 ⇔ (S1: ctx+0x3C..0x3F 在 monitor 入口=1) ∧ (S2: 门 B 前仍≠0) ∧ (S5: msg+4≠0 且 [x20+8]≠0 且全局 bit0x1000=1)。**
> 三者任一不成立就**不应**出现 memcpy 计数；若仍出现 = 判据/地址有误，先查探针。

---

## 八、提高触发概率的操作建议（可从静态条件推出）

1. **下一轮务必恢复 E1**：`file 0x89F834 / VA 0x1_1D2D5834 / PA 0x4_1D2D5834: 60260034 → 1f2003d5`（NOP）。
   这是当前唯一能把 `ctx+0x3C..0x3F` 置非零的补丁；v6.1/v6.2 缺它 ⇒ 结构性 0。
2. **同时保证 h1v3 payload 完整（SDM10 `+0x8E=1`）**：否则 monitor 内 G2 `0x89B050` 会清掉 pas（本轮即使有 E1 也 0）。
   537 §9.2 已证"完整 m7 payload 含 +0x8E=1"；字段级 15 项写入不含 ⇒ 必须用完整结构体段。
3. **先做 E1-only 正对照（推荐，最省事）**：选一个 stock 模式其 drive desc `+0x8E=1`（537 §9.1：SDM1/SDM4/SDM21/SDM22；
   30p 全幅对照 = eSM34→SDM1，见 `deep_sensor_mode` §4.2），只装 E1，**不装 h1v3**，录制 30 s：
   预期 S4 fill 块计数 >0。这样把"E1 是否真的推开门 B"单独判死（避免 h1v3 侧干扰）。
4. **再上 60p h1v3**：E1 + 完整 h1v3 + E2（E2 只改 plan pas，对门 B 无影响，保留作正向指示）。
5. **录制前操作序列**：进入视频/电影录制模式 → 等实时取景稳定 ≥2 s（保证 VdOut 请求流在跑）→ 开始录制 ≥30 s；
   期间避免切换菜单/模式（`request[8]` 阶段变化会改变 monitor 调用频率）。用同一 boot 内多次录制（段）取多组计数。
6. **单变量**：E1 改变全部 eep 派发标志（`ctx+0x32..0x45`），会额外执行 `0x89ECF0/0x89E53C/...` 等 pas 处理块（调用 `0x89AD40`）。
   不要与其它行为补丁同轮；E1 本身不写 NAND/不碰 CE，风险仅限"更多 set-block 请求被提交"。
7. **若只想验证"fill 是否执行"而不求 PAS**：E1-only + 30p 对照即可；无需碰 E2/E3/事件层。

---

## 九、边界与未闭环（○）

1. `0x89B050` 的 `desc[0..3]` 字节 → h1v3 SDM `+0x8E` 的**逐字节对应未反完**（desc 由 `0x89B560`→`0x7F26F0` 链构建）；
   当前引用 537 §9.2 的结论，等级 ◇。需要时下一步：反 `0x7F26F0`（file `0x7F26F0`）看它读哪个 SDM 偏移。
2. `msg+0x28`/`msg+0x40` 语义（builder 从哪里取）未闭环；只知 builder `0x8CBDEC` 填 `msg+4`、`0x8CBE98` memcpy 几何块、`0x8CBE58` 写 `msg+0x90`。
3. 本轮纯离线，**E1 的充要性只在静态上成立**（"不装 E1 ⇒ 门 B 输入=0"是确定性结论；"装 E1 ⇒ 一定 fill"还需 L1/L2/L3 同时满足）。
4. `0x8B4980`（静照 fill）路径的门未展开（非 60p 视频目标）；若将来做静照回归需另立条目。
5. 538 §A6 的"v5.4 E1+ALL PASS 但 plan=0"用 G2 解释是 ◇（与 537 §9.2 自洽，但无该轮 stash 现场）。

---

## 十、可复跑（纯离线）

```bash
cd <workspace>
# 1) 关键地址/字节（file 0 ↔ VA 0x1_1CA36000；PA = VA + 0x3_00000000）
.venv-mac/bin/python - <<'PY'
import struct
d=open('work/compress_pr_app.bin','rb').read(); B=0x11CA36000
for off in (0x89F834,0x89F8A0,0x89D458,0x89E8BC,0x89E8E0,0x89E92C,0x8CB1B0,0xD4BB90,0xD4BBE4,0xD4BCCC):
    print(f'{off:08X}', d[off:off+16].hex())
for off in (0x8A0430,0x89F198,0x89F1F0):
    print(f'ptr {off:08X} = {struct.unpack_from("<Q",d,off)[0]:#x}')
PY
# 2) 反汇编指定区间（可复用 /tmp/dis_s5.py：file 偏移参数）
#    例：.venv-mac/bin/python /tmp/dis_s5.py 0x89D2A0 0x89D470
# 3) CFG/可达性（/tmp/cfg2.py、/tmp/path_s5.py）
#    .venv-mac/bin/python /tmp/path_s5.py 0x89C0E0 0x89E8BC
```

---

## 十一、关键地址速查（file / VA / PA）

| 角色 | file | VA | PA |
|---|---|---|---|
| 派发器 E1 门（cbz） | `0x89F834` | `0x1_1D2D5834` | `0x4_1D2D5834` |
| E1 站写 ctx+0x3C..0x3F | `0x89F8A0–0x89F8AC` | `0x1_1D2D58A0..` | `0x4_1D2D58A0..` |
| 跳过分支清零 ctx+0x37..0x45 | `0x89FD00–0x89FD28` | `0x1_1D2D5D00..` | `0x4_1D2D5D00..` |
| ctx+0x30 ← request[0] | `0x89F4B4` | `0x1_1D2D54B4` | `0x4_1D2D54B4` |
| eep u16（+0x188D8） | — | `0x1_0F8888D8` | `0x4_0F8888D8` |
| monitor 入口（3 调用点） | `0x89C0E0` / `0x89FDE0` / `0x8A0298` / `0x8A02E4` | `0x1_1D2D20E0` / `0x1_1D2D5DE0` / `0x1_1D2D6298` / `0x1_1D2D62E4` | 同 VA−1 前缀→`0x4_` |
| G2 调用 / 实现 | `0x89C438` / `0x89B050` | `0x1_1D2D2438` / `0x1_1D2D1050` | `0x4_1D2D2438` / `0x4_1D2D1050` |
| 链计数（w2） | `0x89D300–0x89D33C` | `0x1_1D2D3300..` | `0x4_1D2D3300..` |
| 门 A 模式读 | `0x89D404–0x89D42C` | `0x1_1D2D3404..` | `0x4_1D2D3404..` |
| **门 B（cbnz）** | **`0x89D458`** | **`0x1_1D2D3458`** | **`0x4_1D2D3458`** |
| **fill 块入口** | **`0x89E8BC`** | **`0x1_1D2D48BC`** | **`0x4_1D2D48BC`** |
| builder / fill thunk 调用 | `0x89E8E0` / `0x89E92C` | `0x1_1D2D48E0` / `0x1_1D2D492C` | `0x4_1D2D48E0` / `0x4_1D2D492C` |
| fill thunk / 实现 | `0x8CB1B0` / `0xD4BB90` | `0x1_1D3011B0` / `0x1_1D781B90` | `0x4_1D3011B0` / `0x4_1D781B90` |
| fill 函数内部门 | `0xD4BBC0..0xD4BC04`、`0xD4BCCC` | `0x1_1D781BC0..`、`0x1_1D781CCC` | `0x4_1D781BC0..`、`0x4_1D781CCC` |
| **msg 固定全局** | — | **`0x1_16EA62D8`** | **`0x4_16EA62D8`** |
| 全局 fill 使能槽 | — | `0x1_1D782078`（一级指针） | `0x4_1D782078` |
| type3/type6 记录池槽 | — | `0x1_1D7820F8` / `0x1_1D782110` | `0x4_1D7820F8` / `0x4_1D782110` |
| cmd2 池（End 侧 5 记录） | — | `0x1_17B74398 + n*0x22B8` | `0x4_17B74398 + n*0x22B8` |
| 静照第二调用点 | `0x8B4980`（函数 `0x8B3840`；builder `0x8B4924`） | `0x1_1D2EA980` | `0x4_1D2EA980` |

# DEEP-S9-DESCRIPTOR · S9 对照：PAS 描述符（`record+0x1C68/+0x1C6C`）的 app 写者、触发链、S9↔S5 差异与移植启示

> 子代理 `deep-s9-descriptor`，2026-12-10 16:0x–17:0x（时间盒 50 min），**纯离线**：
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X，36,160,000 B，VA 基址 `0x1_1CA36000`）、
> `work/s9unpack/compress_pr.app.bin`（S9 V2.1 / MC8259，36,127,440 B，VA 基址 `0x1_1C336000`）、
> `work/emufinish/rtos_x27.bin`（S5M2X RTOS，1,726,976 B）、`work/s9unpack/program_sub/00_rtos.bin`（S9 RTOS，1,839,104 B）
> 及既有报告。**未连相机、未碰 USB、未跑模拟器、未写任何字节**（本报告所有"采样/补丁"均为离线设计单）。
> 换算：**file = VA − 图像基址**（本文一律给 file 偏移）；RTOS 给文件内偏移。
> 等级：**◆ 指令/字节直读可复核**｜**◇ 多源自洽强推断**｜**○ 未闭环**。
> 产物：`work/s9port/open/s9desc_art/{scan_imm2.py,imm_hits2.json,btab_s5.pkl,btab_s9.pkl,xref2.py,xref3.py,scan_imm.log}`（本报告关键事实可复跑）。

---

## 〇、结论先行（给 lead，8 条）

1. **★ 对上级前提的修正（◆）：`record+0x1C68/+0x1C6C` 在 app 内**有**写者——S5 与 S9 都有，且是同一套代码**。
   旧结论"app 内无填充者 ⇒ 生产者必在 RTOS/ISP/CE"（`deep_ce_command.md` §〇-4、§六）**被证伪**：
   该字段由 ISP "set-block" API 用 **`memcpy(record_pool[class][idx]+0x1C68, msg, 0x120)`** 写入。
   - S9 写者 = thunk **`0x8F4160`** → 实现 **`0xD6B740`**；S5 写者 = thunk **`0x8CB1B0`** → 实现 **`0xD4BB90`**。
   - 门：`u32[msg+4] != 0`（该字同时是描述符状态字 `record+0x1C6C`，即 End 的 csel 门）；否则函数直接返回不拷贝。
2. **写者身份是"记录填充 API"，不是一次性函数（◆）**：同一函数按 `msg+4` 解出 **type = bit20..27、idx = bit16..19**，
   把 `msg` 前 `0x120` B 拷入 **`record_pool + idx*记录大小 + 0x1C68`**。记录大小 S5 `0x22B8` / S9 `0x22C8`；
   两个记录池：**type 3 → S5 全局 `[0x1D7820F8]` / S9 `[0x1D0A1CA8]`（idx≤2，3 槽）**，
   **type 6 → S5 `[0x1D782110]` / S9 `[0x1D0A1CC0]`（idx≤1，2 槽）**（◇：3 槽池更可能是视频流水，2 槽更像静照）。
3. **触发链（◆ 指令级，两机逐条同构）**：
   `capture_seq_monitor`（S5 `0x89C0E0` / S9 `0x8C51A0`）
   → **builder**（S5 `0x8CBDA0` @调用点 `0x89E8E0` / S9 `0x8F4CD0` @调用点 `0x8C7C7C`）把 0x120 B 请求消息填到全局 `ctx+0x5E8`
   （memset 0x120；`msg+0=arg1[0]`、**`msg+4=arg1[4]`（type/idx + 状态）**、`msg+8=mode(u16)`；`msg+0xC..0x87` ← `arg5+0x28` 0x78 B；
   `msg+0x88..` 条目表；`msg+0x108..0x11B` 若干标志）
   → **填充 thunk**（S5 `0x8CB1B0` @调用点 `0x89E92C` / S9 `0x8F4160` @调用点 `0x8C7CC8`）→ 上面的 `memcpy`。
   同一分支里还并行填另一块（builder S5 `0x8CBEF0`/thunk `0x8CB1C0` → `+0x1D88` 类；S9 `+0x1FBB0` 平移）。
4. **写者已把 End 的门满足（◇）**：拷完后 `record+0x1C6C = msg+4 ≠ 0`；End（S5 `0xD40758` / S9 `0xD5F8E0`）
   `ldr w2,[x24,#0x1c6c]; cmp; csel` 的门即被打开 ⇒ 只要该填充真的执行，`param+0x90` 就不是 NULL。
   **⇒ S5 60p "描述符 NULL" 不可能是"代码里没写者"，只可能是运行期"没走到/被清掉/数据不满足门"。**
5. **进入填充分支本身还有两道数据门（◇，附精确采样地址）**：
   - **门 A（模式/状态值）**：S5 `0x89D404: ldr x0,[x20,#0x198]; add x0,#0x18,lsl#12; ldrh w0,[x0,#0x854]; cmp w0,#1/#2` 有分岔
     （**S9 同构构造在 `0x8C73B4 add x0,x0,#0x18,lsl#12` / `0x8C73B8 ldrh w0,[x0,#0x854]`，紧随 `0x8C73C0 cmp w0,#1`、`0x8C73C8 cmp w0,#2`，门 B `0x8C7400 cbnz w1,0x8C7C58`**）；
   - **门 B（标志数组扫描）**：S5 `0x89D43C–0x89D458`：从 `x22` 到 `[sp+0xB8]` 逐字节扫 `ldrb w0,[x22],#1`，
     `csel w1,w1,w0,eq`，最后 **`0x89D458: cbnz w1,#0x89E8BC`** —— **扫到任一非零字节才进填充块**（S9：`0x8C7400 cbnz w1,0x8C7C58`）。
   ⇒ **S5 60p 缺触发链的最大候选就在这两道门的数据**（h=2/SDM v=3 与 h=1/SDM v=1 的差异面），不在代码。
6. **S9 与 S5 的代码差异 = 0（该链）**：写者/builder/调用点/门逐条同构；差异仅为结构版本量：
   记录 `0x22B8→0x22C8`、`ctx+0x5E8` 不变、池全局偏移 `+0xB B0`、函数落址平移（写者 `0xD4BB90↔0xD6B740`，`+0x1FBB0`）。
   故 **S9 60p 有 PDAF、S5 60p 没有，不可能由"这条链的代码差异"解释**（与 `deep_ce_command` 结论一致，但把"数据差异"具体化为 §5 两门 + 请求条目数据）。
7. **RTOS 侧（◆ 静态 + ○ 语义）**：S9 RTOS 与 S5M2X RTOS 全镜像（A64 反汇编，skipdata 全复盖）对
   `0x1C68/0x1C6C` 的立即数/访存位移 **均为 0 命中**（对 `0x1020/0x10E0/0x1138/0x13C4/0x1D88/0x1E08` 也 0 命中）。
   ⇒ **RTOS 不是以"固定偏移"身份生产该描述符**；生产者身份坐实为 app 侧（本报告 §1–3）。
   边界（○）：RTOS 仍可能对 app 传来的**不透明 record 指针**做 bulk 拷贝/写入而不出现上述常量——静态无法排除，
   需 L0 采样（§7 S3）才能关死。
8. **对 S5 的移植启示（一句话）**：**不要改 RTOS 补生产者**（app 已有生产者）；先按 §7 的 L0 判据在模拟器/真机上判定
   60p 到底是"没进填充块"还是"进了但内容/顺序不对"，再决定是 **①让 60p 请求带上 type-3 set 条目**（首选，纯数据/调用侧），
   还是 **②app 侧就地合成**（End 前用 S5 自己的 builder+thunk 重填 `record+0x1C68`，或直接 memcpy 30p/S9 模板 0x120 B）。
   **禁止**在未做 L0 前盲写 `record+0x1C68`（六道门未过）。

---

## 一、S9 app 中 `record+0x1C68` 的写者（任务 1 答案）

### 1.1 定位方法（可复跑）

1. 用 Capstone A64 **全镜像反汇编**（`md.skipdata=True` 防中途截断）扫 S9/S5 app + 两份 RTOS，
   收集操作数中出现 `0x1C68/0x1C6C` 的指令（`s9desc_art/scan_imm2.py` → `imm_hits2.json`）。
2. 从"真实立即数"命中出发：S5 `0x00D4BCC4 mov x0,#0x1c68` / S9 `0x00D6B874 mov x0,#0x1c68`（**注意：End 函数内也有
   `0xD40758/0xD5F8E0 mov x9,#0x1c68`，但那是读**）。对 `0xD4BCC4` 前后反汇编，发现其前一条是 `umaddl` 算记录地址、
   后一条是 `add`，再 `bl`（memcpy），构成 **写者**。

### 1.2 ◆ 写者本体（S9，file `0xD6B740`，thunk `0x8F4160`）

入口 `0xD6B740–0xD6B7B0`：`x19=x0`(msg)、`x21=x1`(idx 参数)、`x20=x2`(config 结构)，然后

```
0xD6B794: ldr  w5,[x19,#4]        ; msg+4 = type/idx/status 打包字
0xD6B798: cbz  w5, 0xD6B930       ; ★门：msg+4==0 ⇒ 不拷贝（错误返回）
0xD6B7A8: ldr  x1,[x19,#0x40]     ; 另一路校验（x19+0x28 vs +0x40 相等）
...
0xD6B82C: ldr  w0,[x19,#4]
0xD6B830: ubfx x1,w0,#0x10,#4     ; idx = bit16..19
0xD6B834: ubfx x0,w0,#0x14,#8     ; type= bit20..27
0xD6B83C: cmp  w0,#4 ; 0xD6B844 cmp w0,#2 ; 0xD6B84C cmp w0,#3 ; 0xD6B850 b.ne 错误
0xD6B854: cmp  w1,#2 ; 0xD6B858 b.hi 错误         ; type==3 时 idx 必须 ≤2
0xD6B85C: mov  w0,#0x22c8                          ; ★S9 记录大小
0xD6B860: adrp x2,#0x1d0a1000
0xD6B864: ldr  x22,[x2,#0xca8]                     ; ★记录池指针（全局 .bss 槽）
0xD6B868: umaddl x22,w1,w0,x22                     ; record = pool + idx*0x22C8
0xD6B86C: mov  x2,#0x120                           ; ★描述符大小 0x120 B
0xD6B870: mov  x1,x19                              ; 源 = msg 起点
0xD6B874: mov  x0,#0x1c68
0xD6B878: add  x0,x22,x0                           ; dest = record+0x1C68
0xD6B87C: bl   0x1c337434                          ; memcpy(dest, msg, 0x120)
0xD6B880: mov  x1,#0x2200 ; 0xD6B884 add x1,x22,x1
0xD6B888: str  x21,[x22,#0x2188]                   ; 记录槽回填句柄（S5 为 +0x2178）
0xD6B88C: stp  x2,x3,[x1,#0x50]                    ; 回填 (答 caller)
```

同函数 **type==6** 分支（`0xD6B9AC–0xD6B9BC`）：`mov w0,#0x22c8; ldr x22,[x2,#0xcc0]; cmp w1,#1; b.hi` ⇒
`idx≤1`，走**另一个 2 槽记录池**、同样 `memcpy(+0x1C68, msg, 0x120)`（跳回 `0xD6B86C` 共享拷贝段）。

### 1.3 ◆ 写者本体（S5，file `0xD4BB90`，thunk `0x8CB1B0`）——与 S9 逐条同构

```
0xD4BBE4: ldr  w5,[x19,#4] ; 0xD4BBE8 cbz w5, 0xD4BD80      ; 同门
0xD4BC7C: ldr  w0,[x19,#4]
0xD4BC80: ubfx x1,w0,#0x10,#4 ; 0xD4BC84 ubfx x0,w0,#0x14,#8
0xD4BC88..0xD4BCA0: cmp #4/#2/#3 分派                     ; 同结构
0xD4BCA4: cmp w1,#2 ; 0xD4BCA8 b.hi 错误
0xD4BCAC: mov  w0,#0x22b8                                   ; ★S5 记录大小
0xD4BCB0: adrp x2,#0x1d782000
0xD4BCB4: ldr  x22,[x2,#0xf8]                               ; ★S5 池全局槽
0xD4BCB8: umaddl x22,w1,w0,x22
0xD4BCC4: mov  x0,#0x1c68 ; 0xD4BCC8 add ; 0xD4BCCC bl memcpy(0x120)
0xD4BCD8: str  x21,[x22,#0x2178] ; 0xD4BCDC ldp/stp 回填 ...
0xD4BDFC (type==6): mov w0,#0x22b8; ldr x22,[x2,#0x110]; cmp w1,#1; b.hi; b 0xD4BCBC
```

> **◇ 记录池归属**：填充写的是 `.bss` 里的全局指针槽（S5 `0x1D7820F8/0x1D782110`，S9 `0x1D0A1CA8/0x1D0A1CC0`，
> 相对差 `+0xBB0`），而 End 提交的记录来自**静态字面量记录的 5 个运行期记录地址**
> （S5 file `0xD3F860..0xD3F880` = `0x1_17B74398/0x17B67338/0x17B6DB68/0x17B5E848/0x17B62DC0`，位于 `0x1_17Bxxxxx`
> 共享内存区）。两者是否同一池**静态不可闭合**（全局槽是运行期初始化的 .bss）⇒ 需 L0 对拍（§7 S2）。
> 若同一池：填充后 End 的门必被打开；若不同池：60p 可能"填了另一个记录"——这也是一种待排除的分支。

---

## 二、S9 触发链（任务 2 答案）：谁会调用这个写者、带什么数据

### 2.1 ◆ 调用点（全镜像 BL 交叉引用，`xref3.py`）

| 机器 | 写者 thunk | 调用点 | 所在函数 | 函数归属 |
|---|---|---|---|---|
| S9 | `0x8F4160` | **`0x8C7CC8`** | **`0x8C51A0`**（0x3420 B） | `capture_seq_monitor`（视频/电影 VdOut 链；见 `deep_s9_submit.md` §二） |
| S9 | `0x8F4160` | `0x8DE41C` | `0x8DE24C`（0x524 B） | 静照侧捕获函数族 |
| S5 | `0x8CB1B0` | **`0x89E92C`** | **`0x89C0E0`**（0x3420 B） | 同名视频 capture monitor |
| S5 | `0x8CB1B0` | `0x8B4980` | `0x8B3840`（0x1350 B） | 静照侧捕获（含 `0x8B3EF8` pas 循环族） |

⇒ **视频路径（capture_seq_monitor）本身就会填 PAS 描述符**——两机都有，这是本报告最关键的证伪点。

### 2.2 ◆ 同一分支内"先建 msg、再提交填充"的两对调用

S5（capture monitor `0x89E8B4/0x89E8E0` 与 `0x89E92C`；S9 同构在 `0x8C7C58` 块内）：

```
; S5:
0x89E8C0: add  x22,x22,#0x5e8        ; msg 缓冲 = 全局 ctx + 0x5E8（两机同偏移）
0x89E8CC/0x89E8D8/0x89E8DC: 取参数（mode=[x19,#2]、cfg=sp+0x358、req=sp+0x1d0、x4=[x19,#0x238]）
0x89E8E0: bl   0x8CBDA0              ; ★builder：向 ctx+0x5E8 填 0x120 B 描述符消息
0x89E920: ldr  x0,[sp,#0xb0] ; add x1,x0,#0x190
0x89E92C: bl   0x8CB1B0              ; ★写者 thunk：memcpy → record+0x1C68
（S9 同构：0x8C7C60 add x24,#0x5e8；0x8C7C7C bl 0x8F4CD0；0x8C7CC8 bl 0x8F4160；
  注意 builder 调用点后 0x8C7C80 `ldr x0,[x19,#0x40]; ldr w1,[x0,#4]` 取同一个 header 字）
```

### 2.3 ◆ builder 到底填了什么（= 描述符模板）

S5 builder `0x8CBDA0`（S9 `0x8F4CD0`，语义同）：

```
0x8CBDC4: mov x2,#0x120 ; w1=0 ; x0=x6 ; bl memset        ; ★msg 先清零 0x120
0x8CBDD8: add x4,x22,#0x98 ; add x3,x20,#8
0x8CBDE4: ldr w0,[x23]     ; str w0,[x19]                  ; msg+0x00 = req[0]
0x8CBDEC: ldr w0,[x23,#4]  ; str w0,[x19,#4]               ; ★msg+0x04 = req[4]（type/idx/status 打包字）
0x8CBDF0: strh w24,[x19,#8]                                ; msg+0x08 = mode(u16)
0x8CBE44..0x8CBE54: 循环填 4 项条目（每项 0x20 B，位于 msg+0x88..）
0x8CBE58: str x21,[x19,#0x90]                              ; msg+0x90
0x8CBE70..0x8CBE94: msg+0x108/0x10C/0x110/0x114 + 0x118..0x11B（标志/计数）
0x8CBE98: add x0,x19,#0xc ; bl memcpy(msg+0xC, x20+0x28, 0x78)  ; ★msg+0xC 起 0x78 B = 几何
                                                                    （= 描述符 +0xC = senStripNum 所在块）
0x8CBEA8: ldr w0,[x20,#0xa8] ; str w0,[x19,#0x110]
```

⇒ **描述符 = 请求头（`req[0]`, `req[4]`）+ 模式（u16）+ 0x78 B 几何块 + 4×0x20 B 条目 + 尾部标志**。
`req[4]` 同时决定：①状态字 `record+0x1C6C`（非 0 才过 End 门）；②type/idx（决定拷贝到哪个记录池/slot）。
**⇒ "60p 描述符 NULL" 的最直接可检验含义：要么该块未执行（§5 两门），要么 `req[4]==0` 导致写者提前返回。**

---

## 三、S9 End/StatPas 侧对照（任务 2 后半）

- **◆ End 序列两机逐条同构**：S5 `0xD40758–0xD4076C` / S9 `0xD5F8E0–0xD5F8F4`
  （`mov x9,#0x1c68; add; ldr w2,[x24,#0x1c6c]; cmp; csel x0,x0,xzr,ne; str x0,[x1,#0x90]`）。
  ⇒ 门语义相同：**`+0x1C6C != 0` 才把指针交给 `param+0x90`**。前面已证写者把 `+0x1C6C` 写成 `req[4]≠0`。
- **◆ StatPas 入口两机同构**：S5 `0xCEEE80`（门 `0xCEEFE8`）/ S9 `0xD0E3C0`（门 `0xD0E528`）；
  `[ctx+0x368] = param+0x90 = record+0x1C68`，`[ctx+0x318]` 记录 `+0xC98` 门；`[ctx+0x368]+0xC` 读 senStripNum。
- **◇ S9 描述符门是否由 RTOS 回填：否（本报告证据）**；S9 侧与 S5 一样是 **app 自己填 + RTOS 只消费**。
  即 **S9 的"触发条件差异"不在 End/StatPas，而在 §2 请求消息内容 + §5 进入填充块的两道数据门**。

---

## 四、S9 ↔ S5 差异清单（任务 2/4 的"差在哪"）

| 项 | S5M2X V2.7 | S9 V2.1 | 级别 |
|---|---|---|---|
| 写者实现 | `0xD4BB90`（thunk `0x8CB1B0`） | `0xD6B740`（thunk `0x8F4160`） | ◆ 同构（逐条语义相同） |
| 记录大小 | `0x22B8` | `0x22C8` | ◆ |
| 池全局槽（type3/type6） | `[0x1D7820F8]` / `[0x1D782110]` | `[0x1D0A1CA8]` / `[0x1D0A1CC0]` | ◆（相对 `+0xBB0`） |
| builder | `0x8CBDA0` | `0x8F4CD0` | ◆ 同构（S9 少一级 `x23` 转存，字段相同） |
| msg 缓冲 | 全局 `ctx+0x5E8` | 全局 `ctx+0x5E8`（同偏移） | ◆ |
| 视频调用点 | `0x89E92C`（在 `0x89C0E0` 内） | `0x8C7CC8`（在 `0x8C51A0` 内） | ◆ |
| 进入填充块的门 | `0x89D458 cbnz w1` + `0x89D404/0x89D40C [[x20+0x198]+0x18000+0x854] vs 1/2` | `0x8C7400 cbnz w1` + `0x8C73B4/0x8C73B8/0x8C73C0/0x8C73C8` 同构 | ◆ 代码同构 / ◇ 数据不同 |
| End/StatPas | `0xD40758`/`0xCEEE80` | `0xD5F8E0`/`0xD0E3C0` | ◆ 同构 |
| RTOS 对 0x1C68/0x1C6C 常量引用 | 0 命中 | 0 命中 | ◆ |

**推论（◇）**：S9 60p（SDM24 h=1，PAS v=1）与 S5 60p（h1v3+E2 令 pas=1，v=3）当**代码同构**，
其差异只能落在：①`req[4]` 的 type/idx/状态值；②§5 门 A 的 `+0x854` 模式值；③门 B 扫描的标志数组；
④记录池归属（填充池 vs End 提交池）。这 4 项都能用一次 L0 采样判死（§7）。

---

## 五、触发关键：进入填充分支的两道数据门（◇，精确采样点）

S5 capture monitor 内：

```
0x89D3FC: ldrb w0,[x19,#0x3b] ; cbz w0, 0x89D43C          ; 旁路
0x89D404: ldr  x0,[x20,#0x198]
0x89D408: add  x0,x0,#0x18,lsl#12
0x89D40C: ldrh w0,[x0,#0x854]                              ; ★门 A：模式/状态 u16
0x89D410: cmp  w0,#1 ; b.eq 0x89D430
0x89D418: cmp  w0,#2 ; b.eq 0x89D43C
0x89D420: ldr  x0,[x19,#0xc8] ; bl 0x89AD70                ; 旁路处理
0x89D430: ldr w0,[sp,#0x1d0] ; ldr w1,[sp,#0x1d4] ; bl 0x...  
0x89D43C: mov w1,#0 ; ldr x2,[sp,#0xb8]
0x89D444: ldrb w0,[x22],#1 ; cmp w0,#0 ; csel w1,w1,w0,eq
0x89D450: cmp x22,x2 ; b.ne 0x89D444
0x89D458: cbnz w1, 0x89E8BC                                ; ★门 B：标志数组有非零 → 进填充块
```

- 门 B 的扫描数组起点 `x22`/终点 `[sp+0xB8]` 在 `0x89D3CC/0x89D3D4` 附近设置（`add x0,sp,#0x250; str x0,[sp,#0xC0]` 一族，
  与 `[x19,#0x31/0x32/0x34/0x36/0x37/0x3a/0x3b]` 若干 flag 字节联动）——很可能是**"哪些通道/条目有待下发 set-block"的位图**。
- **S9 同构构造（◆）**：`0x8C73B4 add x0,x0,#0x18,lsl#12` / `0x8C73B8 ldrh w0,[x0,#0x854]`，`0x8C73C0 cmp w0,#1`、`0x8C73C8 cmp w0,#2` 分岔，随后 `0x8C73DC ldr w0,[sp,#0x190]`、`0x8C73E0 ldr w1,[sp,#0x194]`、扫描旗标数组，`0x8C7400 cbnz w1,0x8C7C58`（= S5 0x89D408/0x89D40C/0x89D458 的逐条同构）。
- **为什么这是 S5 60p 的关键候选**：若 60p（h=2 / v=3）时门 A 的 `+0x854` 落到 1/2 分支或门 B 的数组全 0 ⇒ 填充块被跳过
  ⇒ `record+0x1C6C` 保持 Begin memset 后的 0 ⇒ End 的 csel 给 NULL ⇒ StatPas 入口 `[ctx+0x368]==NULL` ⇒ **PD 无事件**。
  这与"h1v3+E2(pas=1) 仍无事件"完全自洽（pas 使能位是另一条常量链，不影响描述符）。

---

## 六、S9 RTOS 侧（任务 3 答案）

- **◆ 全镜像扫描（A64，skipdata 全复盖，`dec=459,776/431,744` 条指令）**：
  S9 `00_rtos.bin` / S5M2X `rtos_x27.bin` 中 **0 处** 指令立即数或访存位移等于 `0x1C68/0x1C6C`；
  对 `0x1020/0x10E0/0x1138/0x13C4/0x1D88/0x1E08` 也 0 处。
- **⇒ ◇ 结论**：**RTOS 不是 PAS 描述符的固定偏移生产者**；该描述符由 app 侧 builder+写者生产（§1–2），
  RTOS 只在 End 投递后做统计消费（`0xDE70B0 → 0xDC9F00 → 0xCEEE80` 链，见 `deep_ce_command.md` §2.3–2.4）。
- **○ 边界（必须诚实保留）**：RTOS 若收到 app 传入的**不透明 record/msg 指针**，可能用 bulk copy/逐字段写而不出现上述常量
  （例如把 0x120 B 整块拷入某记录），**静态无法排除**。关死条件 = L0 采样（§7 S3）：
  在 S5 60p 录制中 dump `record+0x1C68..+0x120` 与填充调用记录，确认写者只有 app 的 `memcpy`。

---

## 七、对 S5 的移植启示（任务 4 答案）与 L0 判据（纯离线设计单，未上机）

### 7.1 先判定，不要先动 RTOS

**不要**按旧假设"去 RTOS 补生产者/触发消息"——生产者已经在 app 里（◆）。S5 的实际缺口只可能是**运行期数据/顺序**。
按下面 S1–S4 顺序做一轮**纯只读 L0 采样**（真机或 S5M2X 模拟器均可；模拟器优先），一次判定 B1/B2/B3：

| 判据 | 采样点 | 判读 |
|---|---|---|
| **S1 填充是否执行** | S5 capture monitor 填充块入口 `0x89E92C`（BL 前，断点记 LR/次数）与写者入口 `0xD4BB90`；**60p vs 30p vs APS-C60p** 各一组 | 60p 命中=执行了（问题在内容/池）；0 命中=没进块 → 看 S2 |
| **S2 两道门的值** | 门 A：`0x89D40C` 后读 `w0`（`[[x20+0x198]+0x18000+0x854]`）；门 B：`0x89D458` 处读 `w1`、及扫描数组 `[x22..[sp+0xB8]]` | 60p 门 A 落 1/2 或门 B w1==0 ⇒ **触发链缺在这两门的数据**（对应 B1 的"没触发"） |
| **S3 描述符与池归属** | 60p 录制中 `record+0x1C68` 的 `msg` 快照（在 `0xD4BCCC memcpy` 前后 dump 0x120 B）；同时 dump End 提交的 5 个记录地址（`0x1_17B7xxxx`）的 `+0x1C68/+0x1C6C` | `+0x1C6C` 非 0 但 End 侧记录为 0 ⇒ **池不是同一个**（B2）；全 0 ⇒ 没执行或 `req[4]==0`（B1） |
| **S4 顺序** | Begin（`0xD3B080` 的 memset `0xD3B518`）与写者 memcpy 的先后（同 record 地址的时间线） | 若写者先于 Begin ⇒ 被 memset 清掉（B3，顺序问题，与 60p 数据无关） |

判据要求能区分三态：**没触发 / 触发了没生效 / 生效了被清掉**（S1 区分①②，S3 区分③，S4 区分清掉）。

### 7.2 判定后的移植路线（按优先级）

1. **路线 A（首选，纯调用/数据侧）：让 60p 的请求带上 type-3 set 条目。**
   `record+0x1C68` 的填充由 capture monitor 处理请求条目时触发；若 S5 60p 的 VdOut/记录请求里没有该条目
   （或 `req[4]` 为 0、或 `[x20+0x198]+0x854` 模式值落 1/2 分支），就在**请求构建层**（VdOut 请求 builder `0x847CB0` /
   请求分发器 `0x89F2A0` / capture monitor 的条目选择）按 30p 的数据形态补齐——**不碰 RTOS、不盲写记录**。
2. **路线 B（app 侧合成，备选）：在 End 提交前用 S5 自己的 builder+thunk 重填。**
   End 前拿到 `record`（Begin 返回/活跃记录）；调用
   `0x8CBDA0(msg=ctx+0x5E8, req 头, mode, cfg...)` → `0x8CB1B0`（或直接一次受控 memcpy 0x120 B）
   把描述符写回 `record+0x1C68`，且 **`record+0x1C6C` 写成非 0**。
   模板获取：S5 30p 运行期 dump 的 0x120 B（最稳），或 S9 运行期 dump（结构相同、记录大小无关，描述符内部 0x120 B 布局同构），
   或由 builder 在 30p 现场生成的值。
   **注意**：必须确认在 Begin memset **之后**、End csel **之前**写；否则被清（S4 判据）。
3. **路线 C（不推荐）：改 RTOS 补生产者。** 本报告静态证据 0 支持（RTOS 无该偏移引用）；除非 S3 出现"app 写者为 0 但记录被填"
   的反例，否则不要走。
4. **禁止**：在 B1 未判定前直接写 `record+0x1C68/0xC98`/CE 寄存器（沿用 `deep_ce_command.md` §九 的红线）。

### 7.3 需要修的历史文档

- `deep_ce_command.md` §〇-4 / §六 / §八 的 **"record+0x1C68 在 app 内无填充者 ⇒ 生产者必在 RTOS/ISP/CE"** 应改为：
  **"app 内存在填充者：thunk 0x8CB1B0 → 0xD4BB90（builder 0x8CBDA0 + capture monitor 调用点 0x89E92C）；
  60p 失效点是运行期触发数据/顺序，而非缺生产者"**（本次 ◆ 证伪）。
- `deep_video_record_source.md` 第 58–59 行"`+0x1C68` 在拷贝范围外 ⇒ 恒 0"应补一句：
  "Begin 只拷 0xD20 ⇒ **Begin 时刻**为 0；但 **Begin 之后由 set-block 写者 0xD4BB90 回填 0x120 B**"。

---

## 八、未闭环/下一刀（○）

1. **记录池归属**（填充池 `.bss` 槽 ↔ End 字面量记录）——需 L0 S3（模拟器可做，成本最低）。
2. **type 3/6 与"视频/静照"的对应**：本报告按 idx 上界（3 槽 vs 2 槽）推 3 槽=视频（◇），需 S1 采样命中值确认。
3. **门 A `+0x854` 的模式语义**：该字在 `[x20+0x198]+0x18000+0x854`，疑为 SDM/TG 模式号；需查传感器模式线既有报告
   （`deep_sensor_mode*.md`、`work/s9pdaf/`）对照 1/2 的含义。
4. **RTOS 对不透明 record 的 bulk 写**：静态 0 命中只排除"固定偏移写者"，不排除 bulk 写（S3 关死）。
5. **S9 运行期对照**：本仓库无 S9 模拟器；若将来有 S9 QEMU，按 §7 S1–S4 同表采 S9 60p/30p，可直接把"差异数据"钉死。

---

## 九、可复跑清单（只读）

```
cd <workspace>
.venv-mac/bin/python work/s9port/open/s9desc_art/scan_imm2.py   # 全镜像 A64 扫描（约 45 s），输出 imm_hits2.json
.venv-mac/bin/python work/s9port/open/s9desc_art/xref3.py       # 生成 btab_s5.pkl / btab_s9.pkl
.venv-mac/bin/python work/s9port/open/s9desc_art/xref2.py       # 写者函数 ← thunk 的 b 引用
# 关键函数反汇编（示例）：
.venv-mac/bin/python - <<'PY'
from capstone import *
d=open('work/s9unpack/compress_pr.app.bin','rb').read()
for i in Cs(CS_ARCH_ARM64,CS_MODE_ARM).disasm(d[0xD6B740:0xD6B8C0],0x1C336000+0xD6B740):
    print(f'{i.address-0x1C336000:08X} {i.bytes.hex()} {i.mnemonic} {i.op_str}')
PY
```

## 十、关键地址速查（file 偏移）

| 角色 | S5M2X V2.7 | S9 V2.1 |
|---|---|---|
| 视频 capture monitor | `0x89C0E0` | `0x8C51A0` |
| builder（填 ctx+0x5E8 的 0x120 B 描述符消息） | `0x8CBDA0` | `0x8F4CD0` |
| 填充 API thunk（+0x1C68） | `0x8CB1B0` | `0x8F4160` |
| 填充实现（memcpy → record+0x1C68, 0x120 B） | `0xD4BB90` | `0xD6B740` |
| 视频内调用点（builder / filler） | `0x89E8E0` / `0x89E92C` | `0x8C7C7C` / `0x8C7CC8` |
| 进入填充块的门 B（`cbnz w1`） | `0x89D458` | `0x8C7400` |
| 门 A 模式值（`+0x854` 读） | `0x89D408/0x89D40C` | `0x8C73B4/0x8C73B8` |
| End（param+0x90 ← record+0x1C68） | `0xD3F920`（门 `0xD40758`） | `0xD5EA90`（门 `0xD5F8E0`） |
| StatPas | `0xCEEE80`（门 `0xCEEFE8`） | `0xD0E3C0`（门 `0xD0E528`） |
| RTOS 二进制 / 常量命中 | `work/emufinish/rtos_x27.bin` / 0 | `work/s9unpack/program_sub/00_rtos.bin` / 0 |

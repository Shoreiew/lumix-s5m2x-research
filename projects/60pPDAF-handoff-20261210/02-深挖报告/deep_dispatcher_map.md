# deep_dispatcher_map · 视频派发器 `0x89F2A0` 全映射与 E1/E2 因果闭环（纯离线）

> 子代理 `deep-dispatcher-map`，2026-12-10 14:35–15:0x（时间盒 55 min），**纯离线**：
> 未连相机、未碰 USB、未写 NAND/固件/DRAM、未改 `analysis/`。
> 只读 `work/compress_pr_app.bin`（S5M2X V2.7 / MC8223X `compress_pr` app，36,160,000 B，
> sha256 前 16 `75a4946f2b762f0b…`）与 `work/s9unpack/compress_pr.app.bin`（S9 V2.1，`d0f3c58b47ca58a9…`）。
>
> 约定：**file = VA − 图像基址**；S5 基址 VA `0x1_1CA36000`（PA = VA + `0x3_00000000`）；S9 基址 VA `0x1_1C336000`。
> 证据等级：**◆ 指令/字节直读可复核**｜**◇ 多源/指令级强推断**｜**○ 未闭环（须运行期）**。
> 复跑：`work/s9port/open/d9.py`（capstone）、`/tmp/an.py`（本轮临时工具，见 §10）。

---

## 〇、给 lead 的 8 条结论（先看这张）

1. **`ctx` 与 `request` 的映射已精确闭环（◆）**：派发器唯一入参 `x0 = request`（→`x28`）；
   `ctx = sp+0x158` 的**栈对象**（大小 ≥0x280，非堆）。`ctx+0x30 = sp+0x188 = request[0]`，
   但它在 `0x89F4D0` 还有**第二个清零写点**（`0x8A6EF0()!=0` 时清 0）⇒ 到 `0x89F834` 的门时
   `ctx+0x30` 不一定是 `request[0]`。`ctx+0x3C..0x3F = sp+0x194..0x197`。
2. **537 D2 的核心疑问是误读（◆）**："反汇编里是 sp 相对"≠基址不明——**sp 相对正是 ctx 相对**，
   因为 `ctx` 就是派发器自己的栈局部。537 要求补的 `sp+偏移 ↔ ctx/request` 映射见 §2/§3，
   原 agent 断言 1/2/3 **全部成立**（仅需 3 处精度修正，见 §7）。
3. **跳过分支清零点清单（◆）**：`ctx+0x32`（`0x89FD00/sp+0x18a`）＋ `ctx+0x37..0x45`
   （`0x89FD0C..0x89FD24` 七个 strb ＋ `0x89FD28 stur d0,[sp,#0x18f]` 覆盖 `+0x37..+0x3E`）。
   536 的 "`ctx+0x37..0x45`" 成立，**漏写了 `+0x32`**。
4. **该 ctx 的消费者（◆）**：指针链 `0x89FDDC x0=sp+0x158` → `0x89C0E0`（`x19=x0`）→
   `0x89C520 x0=x19` → builder `0x89BE60` 的 `x20`。builder 读 `ctx+0x37..0x44`（`+0x45` 无读者）；
   `ctx+0x3C..0x3F` 经循环写 `dest+0xBC/0xC8/0xD4/0xE0` = **plan+0xC98/CA4/CB0/CBC**。
5. **★ 新发现：E1 与 builder 之间还有第二道门 `0x89B050`（◆ 指令 / ◇ 语义）**：
   capture main 在调 builder **之前**（`0x89C438`，直线路径）先调 `0x89B050(ctx, desc)`；
   该函数首循环：`if ctx[0x3C+i]!=0 && desc[i]==0 → ctx[0x3C+i]=0`（i=0..3）。
   ⇒ **E1（NOP `0x89F834`）把 flag 写进 ctx 后，会被这道门清掉**，除非 VdOut 描述符
   `desc[0..3]!=0`。所以 E1 不是"恒等于 plan pas=1"。
6. **第二道门的输入来自 drive 描述符表（◆ 静态表已解出）**：`desc[0..3]` 由 `0x7F26F0` 写，
   源头是 `ctx+0x1B0` 指向的 **drive 描述符的 `+0x8E` 字节**（`0x982930` 查表 → `0x978230/0x983630`
   拷 `+0x8A..+0x8E`）。描述符表：VA `0x1_1EAFA320`（file `0x20B4320`），24 项×0x10（`{u32 id,u32 pad,u64 ptr}`），
   描述符 stride 0xC0；**`+0x8E==1` 的只有 id={1,12,13,23}，其余 21 个为 0**。
   ⇒ "60p 打不开"的候选第二门 = 60p 所用 drive 的 `+0x8E=0`（○ 需运行期 drive id 确认）。
7. **构建者参数溯源（◆）**：builder 调用点是 **`0x89C524`**（不是 `0x89C558`；`0x89C558` 是
   紧接着的 Begin thunk `0x8CB110` 调用点）。`x0=x19=ctx`、`x1=x22=[sp_cap+0xf0]`（○ 具体值）、
   `w2=w23`（`0x8CB450` 返回）、`x3=sp+0x930+0xBDC=plan+0xBDC`；builder 内 `x19=dest=plan+0xBDC`。
8. **最小正确补丁点（针对"plan+0xC98=1"）**：
   - 若只要 `plan+0xC98=1`：**单点最小 = `0x89BFF0`（E2：`22144038`→`22008052`）**——它位于两道门**下游**，
     直接决定 4 个 enable 字节，绕开 G1（request[0]）与 G2（`0x89B050` 清洗）。
   - **E1 单独不足**（G2 会清）；语义完整的最小组合 = `E1(0x89F834 NOP)` + **`NOP 0x89B068`**
     （`7ff00039`→`1f2003d5`，清零点），共 2×4 B，保留 per-slot 语义。
   - 真正上游（设计正确）修法在 **drive 描述符 `+0x8E` / drive id 选择**，不是代码补丁。

---

## 一、派发器 `0x89F2A0` 的完整上下文

### 1.1 入口与寄存器（◆）

```
file 0x89f2a0  mov  x16,#0x1790 ; sub sp,sp,x16          ← 帧 0x1790
file 0x89f2a8  stp  x19,x20,[sp,#0x20] … x27,x28,[sp,#0x60]; str x30,[sp,#0x70]
file 0x89f2bc  mov  x28,x0                                ← 唯一入参 = request
file 0x89f2c0  mov  x2,#0x1638 ; mov w1,#0 ; add x0,sp,#0x158 ; bl 0x25C(memset)
```
- **入参寄存器**：只有 `x0` 有意义（= `request`，来自 `0x8402F0` 的 `x0`）。`x1..x7` 在读取前即被
  `0x89F2C4 mov w1,#0` 等覆盖（◆ 无入参用途）。
- `x28 = request`（0x89F2BC），全程用于读 `[request+0/4/8/…]`；`x19/x21/x23/x26` 等被
  `adrp` 置为全局页 `0x11D2D6000`（字面量槽基址）；`x29` 未用。
- **ctx = `sp+0x158`**（0x89F2C8 memset 0x1638 字节覆盖 `0x158..0x1790`），
  之后以 `add xN,sp,#…` 或 `x0=sp+0x158` 使用；**不是堆对象，也没有固定寄存器保存**
  （传参前用 `add x0,sp,#0x158` 现算）。

### 1.2 sp 帧布局（◆ 结构边界，○ 部分内容）

| sp 范围 | 结构 | 生产者/证据 |
|---|---|---|
| `0x000..0x108` | 标量/变参临时区（含 `[sp]`、`[sp+8]` 作为第 9/10 个调用参数；`sp+0x88` 存全局页常量；`sp+0x90` 全局指针） | 0x89F384..0x89F3FC |
| `0x108..0x158` | aux 块：`x0=sp+0x158, x1=sp+0x108` 传给 capture main `0x89C0E0` | 0x89FDD8-0x89FDE0；内容 ○ |
| **`0x158..0x3D8`** | **ctx（0x280）**：`+0x00..0xE0` = request/eep 拷贝+标志；`+0xE0`(=sp+0x238) = 结构 A（`0x83ECB0(request+0x20)` 填）；`+0x1B0`(=sp+0x308) = **drive 描述符指针**（`0x83EC90(request+0x20)` → `0x982930` 查表） | 0x89F344/0x89F35C/0x89F434..0x89F4B4 |
| `0x3E0..0x1778` | 0x1398 B 模板整块拷贝（src `*(0x11D2D6410)` = VA `0x1_16EA4360` 对象） | 0x89F594-0x89F5BC memcpy |
| `0x1778` | 指针（`0x8961F0` 返回对象；`+8` 状态、`+0xC`/`+0x10` 写） | 0x89F5C0..0x89F5F0 |
| `0x1780..0x1790` | 尾标量：`+0x1780..0x1783 ← request+0x3C..0x3F`、`+0x1784 ← request+0xBC`、`+0x1788 ← request+0xC0` | 0x89F5F4-0x89F604、0x89F95C-0x89F970 |

> 注：`0x89F5F4/0x89F5F8` 的形式是 `x1=sp+0x1030; strb [x1,#0x750]`，其绝对地址 = `sp+0x1780`；
> 不要读成"0x1030 处的结构体字段"（这是本轮第二个易误读点）。

### 1.3 request 指针来源（◆）

```
4 个 VdOut 构造器（各自栈上 request 对象）
  ├ 0x4EBDA0: request=sp+0x50 （0x4EBEAC add x0,sp,#0x50; 0x4EBEB0 bl 0x8402F0）
  ├ 0x4EC180: request=sp+0x20 （0x4EC1F4; 0x4EC1FC）
  ├ 0x84C470: request=sp+0x70 （0x84C684; 0x84C688）
  └ 0x84E1A0: request=sp+0x70 （0x84E3A0; 0x84E3A8）
        ↓ x0
0x8402F0(x0=request, x1=…)                                   ← 唯一调用者
  file 0x8402f8 mov x20,x0; file 0x840300 bl 0x89F2A0        (x0 未改 = request)
        ↓
0x89F2A0: x28 = x0 = request
```
`request` 是调用者的**栈对象**（非堆）；派发器不保留 request 指针到 builder（builder 用的是 ctx）。

### 1.4 `sp+0x188`（= `ctx+0x30`）的精确映射（◆ 全写点穷举）

| site | 指令 | 语义 |
|---|---|---|
| `0x89F4B4` | `strb w2,[sp,#0x188]` | `ctx+0x30 = request[0]`（`w2` 在 `0x89F428` 从 `[x28]` 读出） |
| `0x89F4B8..0x89F4D0` | `bl 0x8A6EF0` → `tst w0,#0xff; b.eq; ldrb w0,[sp+0x188]; cbz; strb wzr,[sp,#0x188]` | **若 `0x8A6EF0()&0xff != 0` 且 `ctx+0x30!=0` → 清 0** |
| `0x89F834` | `ldrb w0,[sp,#0x188]`；`cbz w0,0x89FD00` | 唯一消费者（门） |
| `0x89FA48` | `ldrb w0,[sp,#0x188]; and w0,w27,w0; strb w0,[x24]` | 第二消费者：进 VdOut 描述符（与 `w27=request[0]` 相与） |

全函数对 `[sp,#0x188]` 的写点**只有上面 2 个**（本轮 store 扫描 0 命中它处）⇒
**"`ctx+0x30=[request+0]`" 成立，但只是"初值"，到门时不保证等于 `request[0]`**。

---

## 二、验证"跳过分支清零"（537 D2 断言 2）

### 2.1 跳过分支 `0x89FD00..0x89FD2C` 精确清单（◆）

`ctx = sp+0x158`：

| site | 指令 | 目标 | ctx 偏移 |
|---|---|---|---|
| `0x89FD00` | `strb wzr,[sp,#0x18a]` | sp+0x18a | **ctx+0x32** |
| `0x89FD04` | `movi v0.2s,#0` | — | — |
| `0x89FD08` | `add x0,sp,#0x230` | — | — |
| `0x89FD0C` | `strb wzr,[sp,#0x197]` | sp+0x197 | ctx+0x3F |
| `0x89FD10` | `strb wzr,[sp,#0x198]` | sp+0x198 | ctx+0x40 |
| `0x89FD14` | `strb wzr,[sp,#0x199]` | sp+0x199 | ctx+0x41 |
| `0x89FD18` | `strb wzr,[sp,#0x19a]` | sp+0x19a | ctx+0x42 |
| `0x89FD1C` | `strb wzr,[sp,#0x19b]` | sp+0x19b | ctx+0x43 |
| `0x89FD20` | `strb wzr,[sp,#0x19c]` | sp+0x19c | ctx+0x44 |
| `0x89FD24` | `strb wzr,[sp,#0x19d]` | sp+0x19d | ctx+0x45 |
| `0x89FD28` | `stur d0,[x0,#-0xa1]` → 目标 `sp+0x18f`，8 字节 | sp+0x18f..0x196 | **ctx+0x37..0x3E** |
| `0x89FD2C` | `b 0x89F958` | 汇合点 | — |

⇒ 跳过分支清零集合 = **{ctx+0x32} ∪ {ctx+0x37 … ctx+0x45}**（1+15 字节）。
536/537 的 "`ctx+0x37..0x45`" **成立**（还多清 `+0x32`，而 `+0x32` 在真分支被置 1）。

### 2.2 真分支（eep 站）写同一批字段（◆）

入口：`0x89F838 mov w0,#1; 0x89F83C strb w0,[sp,#0x18a]`（ctx+0x32=1）→
`adrp/ldr` 取 eep 基址：`x23 = *(0x11D2D6430) + 0x18000`（VA `0x1_0F870000+0x18000`，运行期 eep 映射），
随后读 `[x23+0x8D8]`（u16，**= eep_fix+0x188D8**，与 534 §10.1 一致）：

| eep 源 | 指令 | 目标 ctx 字段 | 值 |
|---|---|---|---|
| `[x23+0x8D8]` bit7（`eor #0x80;ubfx7`，`csel` 与 w20） | 0x89F84C-0x89F860 | ctx+0x36 | !bit7（条件） |
| bit1（`tst #2`+`ccmp w27`） | 0x89F864-0x89F870 | ctx+0x37 | !bit1 |
| bit8（`eor #0x100;ubfx8`） | 0x89F874-0x89F878 | ctx+0x38 | !bit8 |
| bit9（`eor #0x200;ubfx9`） | 0x89F880-0x89F884 | ctx+0x39 | !bit9 |
| bit11（`eor #0x800;ubfx0xb`） | 0x89F88C-0x89F894 | ctx+0x3A | !bit11 |
| bit12 或 `0x89AEF0()` 条件 | 0x89F8D0-0x89F8F0 | ctx+0x3B | 条件 |
| **bit13（`eor #0x2000;ubfx0xd`）** | **0x89F898-0x89F8AC** | **ctx+0x3C/+0x3D/+0x3E/+0x3F** | **!bit13（官方 eep=0x0713 ⇒ 1）** |
| bit0 | 0x89F8B0-0x89F8B8 | ctx+0x40/+0x41 | bit0 |
| `[x23+0x8DB]` bit0（`eor #1`） | 0x89F8BC-0x89F8CC | ctx+0x42/+0x43 | !bit0 |
| bit14（`eor #0x4000;ubfx0xe`） | 0x89F908-0x89F91C | ctx+0x44 | !bit14 |
| `[x23+0x8DA]` bit0（`mvn;and #1`） | 0x89F920-0x89F934 | ctx+0x45 | !bit0 |

### 2.3 谁读 ctx+0x37..0x45：指针链与 builder 映射（◆）

```
0x89FDDC add x0,sp,#0x158            ; ctx
0x89FDE0 bl  0x89C0E0                ; capture main；0x89C0FC mov x19,x0
0x89C520 mov x0,x19                  ; ctx 原样
0x89C524 bl  0x89BE60                ; builder；0x89BE70 mov x20,x0
```
builder `0x89BE60` 对 `x20=ctx` 的读取→写入 `dest`（`dest=plan+0xBDC`，见 §5）：

| builder 源 | dest 偏移 | → plan 绝对偏移 |
|---|---|---|
| ctx+0x31 | +0x00 | +0xBDC |
| ctx+0x32 | +0x48 | +0xC24 |
| ctx+0x34 | +0x98 | +0xC74 |
| ctx+0x36 | +0xA4 | +0xC80 |
| **ctx+0x37** | **+0xA8** | **+0xC84** |
| ctx+0x38/39/3A/3B | +0xB8/…/+0xBB | +0xC94/+0xC95/+0xC96/+0xC97 |
| **ctx+0x3C** | **+0xBC** | **+0xC98**（循环 1） |
| **ctx+0x3D** | **+0xC8** | **+0xCA4**（循环 2） |
| **ctx+0x3E** | **+0xD4** | **+0xCB0**（循环 3） |
| **ctx+0x3F** | **+0xE0** | **+0xCBC**（循环 4） |
| ctx+0x40 | +0xEC | +0xCC8 |
| ctx+0x41 | +0xF4 | +0xCD0 |
| ctx+0x42 | +0xFC | +0xCD8 |
| ctx+0x43 | +0x104 | +0xCE0 |
| ctx+0x44 | +0x105 | +0xCE1 |
| ctx+0x45 | — | **无读者（builder 不读）** |

**⇒ 是否"指向它"的答案：是。** builder 的 `x20` 就是该栈 ctx（同一指针，无拷贝）；
`ctx+0x37..0x44` 全部落到 plan+0xC84..0xCE1。**但**：`ctx+0x3C..0x3F` 在到达 builder 前会被
§6 的第二道门 `0x89B050` 条件清零——这是 537 没发现的断点。

---

## 三、验证"构造器清 request+0"（537 D2 断言 3）

4 个构造器函数入口、request 基址、清零站点（◆ 全部直读）：

| 构造器（函数起点） | 传给 `0x8402F0` 的 x0 | request+0 清零站点 | 字节 | 是否=request+0 |
|---|---|---|---|---|
| `0x4EBDA0` | `0x4EBEAC add x0,sp,#0x50` | `0x4EBE88 strb wzr,[sp,#0x50]` | `ff430139` | ✅（**条件**：`0x4EBE84 cbz w20,0x4EBF60` 跳走则不清） |
| `0x4EC180` | `0x4EC1F4 add x0,sp,#0x20` | `0x4EC1EC strb wzr,[sp,#0x20]` | `ff830039` | ✅ 无条件 |
| `0x84C470` | `0x84C684 add x0,sp,#0x70` | `0x84C4F8 strb wzr,[sp,#0x70]` | `ffc30139` | ✅ 无条件 |
| `0x84E1A0` | `0x84E3A0 add x0,sp,#0x70` | `0x84E2F4 strb wzr,[sp,#0x70]` | `ffc30139` | ✅ 无条件 |

佐证（◆）：对每个函数做 `sp+imm` store 扫描，`request+0` 的写点**每个函数只有 1 处**（上表）；
`request+8`（= opcode，派发器 `0x89F320` 读 `[x28+8]`）由 `0x4EBA20` 统一写 `[x19+8]=w26`，
ctor1 在 `0x4EBE08-0x4EBE18` 算出 `0x64/0x67`（`w1` 变体：`0x4ECB14` 传 0、`0x4ECB40` 传 1），
ctor2 固定 `0x67`（`0x4EC1D8 mov w3,#0x67`）⇒ 属于视频 VdOut 家族 opcode（0x64..0x69）。

> 精确修正：断言"4 个构造器**显式**清 0"成立；但 **ctor1 是有条件的**（`w20==0` 时走 `0x4EBF60`
> 分支，该分支无 request+0 写点 ⇒ 该路径 request[0] 语义为"未初始化/保持"，○ 留待运行期）；
> 且派发器端还有 §1.4 的第二次清零，所以"清 0 ⇒ 门恒 0"只在 ctor2/3/4 无条件路径上成立。

---

## 四、E1 语义闭环（537 D10）：成立，但中间多一道门

### 4.1 补丁字节（◆ 直读原字节）

| 补丁 | file / PA | 原字节 | 新字节 | 语义 |
|---|---|---|---|---|
| E1 | `0x89F834` / `0x4_1D2D5834` | `60260034` | `1f2003d5` | `cbz w0,0x89FD00` → NOP（恒走 eep 站） |
| E2 | `0x89BFF0` / `0x4_1D2D1FF0` | `22144038`（`ldrb w2,[x1],#1`） | `22008052`（`mov w2,#1`） | builder 循环源恒 1 |

### 4.2 E1 的因果链（◆ 逐指令）

1. NOP 后必进 `0x89F838`：`ctx+0x32=1`，并按 §2.2 写 `ctx+0x36..0x45`；
2. `ctx+0x3C..0x3F = !eep_fix+0x188D8.bit13`；官方 eep `0x0713`（bit13=0）⇒ **1**；
3. 指针链（§2.3）把同一 ctx 交给 builder 的 x20；
4. builder 循环 `0x89BFEC..0x89C004`（`x1=ctx+0x3C`，`x3=dest+0xEC`，4 次、步长 0xC）：
   `ldrb w2,[x1],#1; strb w2,[x0]; stp wzr,wzr,[x0,#4]; add x0,x0,#0xC; cmp; b.ne`
   → `dest+0xBC/0xC8/0xD4/0xE0` = `ctx+0x3C/+0x3D/+0x3E/+0x3F`；
5. caller `0x89C518 add x0,sp,#0x930; 0x89C51C add x3,x0,#0xBDC` ⇒ `dest=plan+0xBDC`
   ⇒ **plan+0xC98/CA4/CB0/CBC**；
6. plan 是 capture main 的栈局部（`0x89C450..0x89C480`：`memset(sp+0x930,0,0xD20)`），
   builder 之后**无其他写者**（`sp+0x15C8` 写点扫描 0 命中；见 §5.3）；
7. `0x89C544..0x89C558` 把 `x1=sp+0x930(plan)`、`x2=sp+0x1D0` 交给 thunk `0x8CB110`
   （`0x8CB140 b 0xD3B080`）；Begin `0xD3B080` 在 `0xD3B4EC-0xD3B528`
   `memset(record,0,0x22B8)` + `memcpy(record, plan, 0xD20)` ⇒ **record+0xC98.. = plan+0xC98..**。

### 4.3 ★ 第二道门：`0x89B050`（本报告最重要新增证据）

capture main `0x89C0E0` 在"建 desc → sanitize → builder"直线块里（◆）：

```
0x89C320 mov x2,#0x2D8 ; 0x89C328 add x0,sp,#0x358 ; 0x89C32C bl 0x25C      ; memset(desc,0,0x2D8)
0x89C330 x6=sp+0x358 ; 0x89C34C bl 0x89B560(x0=ctx,x6=desc,…)               ; 建 desc（含 drive/PD 字段）
0x89C430 mov x1,x19(=ctx)
0x89C434 add x0,sp,#0x358(=desc)
0x89C438 bl 0x89B050                                                        ; ★ sanitize(ctx,desc)
0x89C43C..0x89C4C8                                                          ; （无分支，直线）
0x89C4CC bl 0x89BB70(ctx) ; 0x89C4F0 bl 0x89BD10(ctx,…)
0x89C524 bl 0x89BE60(builder)                                               ; 读 ctx+0x3C..0x44
```
`0x89B050` 首循环（◆）：

```
0x89B054 loop_i: x3 = ctx + i            (i=0..3，0x89B070 cmp x2,#4)
0x89B058 ldrb w4,[x3,#0x3c]              ; ctx[0x3C+i]
0x89B05C cbz  w4, next                   ; 0 → 不处理
0x89B060 ldrb w4,[desc+x2]               ; desc[i]
0x89B064 cbnz w4, next                   ; 非 0 → 保留
0x89B068 strb wzr,[x3,#0x3c]             ; desc[i]==0 → 清 ctx[0x3C+i]
```
随后 `0x89B078..0x89B0D8` 对 `ctx+0x40..0x43` 再做一次条件清（依据 `*(desc+0x118)+0x50/0xC0/0x120/0x198`）。

**⇒ 结论：E1 把 flag 写进 ctx 板上钉钉，但 `0x89B050` 会在 builder 读之前清掉
`ctx+0x3C..0x3F`（all-or-nothing，见 4.4），使 plan+0xC98 可能仍为 0。**
这正是 537 D10"未闭环"缺失的一环，也解释 536 §11.3/E1 上机"plan pas 仍 0"的可能机制
（537 D1 的"事后读易失字段"问题同时存在，两者不冲突）。

**逻辑收紧（◆）**：`0x89C438`（sanitize）→ `0x89C43C..0x89C520` → `0x89C524`（builder）
这一段**没有任何分支指令、且 0x89C43C..0x89C4C8 无任何跳转目标**
（对本段各地址做 branch-target 扫描 = 0 命中）⇒ **只要 builder 被执行并写 plan+0xC98，
`0x89B050` 必然已在同一次调用里先执行过**。因此 G2 不可能被"跳过"：
E1 的效果**必然**要经过 G2 过滤；只有 E2（直接改 builder 循环常量）能绕开 G2。

### 4.4 第二道门的输入：desc[0..3] 与 drive 描述符（◆ 静态 / ○ 运行期取值）

`desc[0..3]` 由 `0x7F26F0`（被 `0x89B560` 在 `0x89B814` 以 `x0=sp_cap+0x174, x1=desc` 调用）写：

```
0x7F2930 mov w0,#1
0x7F2940 ldrb w1,[x20]        ; x20 = sp_cap+0x174
0x7F2944 cbz w1,0x7F2C28      ; =0 → 清 desc[0..3]（0x7F2C28/30 四个 strb wzr）
0x7F2948 strb w0,[x19]        ; desc[0]=1
0x7F294C strb w0,[x19,#1]     ; desc[1]=1
0x7F2950 ldrb w1,[x20,#0x44]  ; x20+0x44 = sp_cap+0x1B8
0x7F2954 cbz w1,0x7F2C30      ; =0 → 清 desc[2..3]
0x7F2958 strb w0,[x19,#2] ; 0x7F295C strb w0,[x19,#3]
0x7F2960..0x7F299C            ; 尺寸门：若计算宽或高 ≤0x3F → 再清（可能清全部/清 2..3）
```
输入字节溯源（◆）：
- `[sp_cap+0x174] = [sp_cap+0x80]`（`0x89B748 ldrb w0,[sp,#0x80]; 0x89B74C strb w0,[sp,#0x174]`）；
- `[sp_cap+0x7C..0x80]` 由 `0x978230`（经 `0x9782C0` 尾调用，真身 `0x983630`）从
  **`x0 = ctx+0x1B0` 指向的 drive 描述符** 拷 `+0x8A..+0x8E`（`0x98363C-0x983660`：
  `[x0+0x8A]→[x1]`、`+0x8B→[x1+1]`、`+0x8C→[x1+2]`、`+0x8D→[x1+3]`、`+0x8E→[x1+4]`）；
  ⇒ **`desc[0..3]` 的开关字节 = drive 描述符 `+0x8E`**。
- `[sp_cap+0x1B8]` = `0x37BD30()` 返回值 = 常量 `1`（`0x37BD30 mov w0,#1; ret`）——
  但它在 `[x20]==0` 时不会救场（先跳 0x7F2C28 把 4 个全清）。
- `ctx+0x1B0` 的来源：`0x89F360 x1=sp+0x308(=ctx+0x1B0); x0=[request+0x20]; bl 0x83EC90`；
  `0x83EC90` → `0x83CCF0(request+0x20)` 取 `[ptr+0x1C]` 经映射表得 id → `0x982930(id, ctx+0x1B0)`
  查表把描述符**指针**写入 `[ctx+0x1B0]`。`request+0x20` 由 `0x4EBA20` 置为
  `movie_ctx+0x78`（analysis/320：movie ctx `0x1_15D28EE0` 的 `+0x78` = drive_info）。

**drive 描述符表（◆ 已解出，可直接复核）**：
```
id 映射表  = *(u32*)(VA 0x1_1EAD4810)（file 0x209E810）  ; id = table[drive_info+0x1C]
描述符表  = VA 0x1_1EAFA320（file 0x20B4320），24 项 ×0x10 = {u32 id, u32 pad, u64 descVA}
描述符    stride 0xC0；+0x8E 字段 = "desc flag" 开关
+0x8E==1 的 id：{0x01, 0x0C, 0x0D, 0x17}   （其余 20 个为 0）
```
⇒ **60p 若要过第二道门，必须走到 `+0x8E==1` 的 drive 描述符；若 60p FF drive 落在
`+0x8E==0` 的 id 上，E1 写了也会被清**。这是"60p 打不开"的第二道门候选，
属"code 层以下的数据/模式表缺口"（○ 需要运行期 drive id 才能定论）。

---

## 五、构建者 `0x89BE60` 参数溯源（537 任务 5）

### 5.1 调用点与寄存器（◆）

**校正任务描述**：builder 调用点是 **`0x89C524`**；`0x89C558` 是紧随其后的
Begin thunk `0x8CB110` 调用点（同一函数 `0x89C0E0` = capture main / capture_seq_monitor，
两点相距 0x34 B）。531/534 中"caller 0x89C558"应理解为"同一调用块"。

```
0x89C4C8 mov x0,x19              ; ctx
0x89C4CC bl  0x89BB70
0x89C4F0 bl  0x89BD10(ctx, x22, plan+0xB08)
0x89C518 add x0,sp,#0x930        ; plan base
0x89C51C add x3,x0,#0xBDC        ; ← x3 = plan+0xBDC = dest
0x89C520 mov x0,x19              ; ← x0 = ctx
0x89C524 bl  0x89BE60            ; builder(x0=ctx, x1, w2, x3=dest)
```
| builder 参数 | 来源（◆） |
|---|---|
| `x0` → 内部 `x20`（source ctx） | `x19` = `0x89C0FC mov x19,x0`（入口 x0）= 派发器 `sp+0x158` 的 ctx |
| `x1` → 内部 `x25` | `x22 = 0x89C474 ldr x22,[sp,#0xf0]`；`[sp+0xf0]` 由 `0x89C108 stp xzr,xzr` 清零，且其地址作为栈参数传给 `0x8CB2E0`（`0x89C2E4/0x89C308/0x89C31C`）⇒ **具体值 ○**（可能是子块指针或 0） |
| `w2` → 内部 `w26` | `w23 = 0x89C498 mov w23,w0`，`w0 = 0x8CB450(...)`（0x89C494） |
| `x3` → 内部 `x19`（dest） | `plan+0xBDC`；plan = capture main 栈局部 `sp+0x930`（`0x89C450..0x89C480 memset 0xD20`） |

builder 内：`0x89BE7C mov x19,x3`（dest）；循环结束限 `0x89BF94 add x3,x19,#0xEC`；
循环 `0x89BFEC..0x89C004` 从 `x19+0xBC` 到 `x19+0xEC`，步长 0xC ⇒ **4 次**
（`(0xEC-0xBC)/0xC = 4`），写 `dest+0xBC/0xC8/0xD4/0xE0`。

### 5.2 `x19` 与 `plan+0xBDC` 的关系（◆）

- `x19(dest) = plan + 0xBDC`，**不是** plan 本身；plan 是 `0xD20` B 的记录模板；
- `plan+0xBDC` 起是 VdOut/begin_in 参数块（dest+0x00..dest+0x105 = plan+0xBDC..plan+0xCE1，
  全部 < 0xD20 ⇒ 会被 Begin 的 `memcpy 0xD20` 完整带进 record）；
- 与 thunk 的关系：`0x89C54C x1=sp+0x930`（plan）→ `0x8CB110` → `0xD3B080`（◆ 逐指令：
  `0x8CB140 b 0xD3B080`；Begin `0xD3B4EC memset 0x22B8`、`0xD3B51C memcpy 0xD20`）。

### 5.3 plan 写者穷举（◆）

- `plan+0xC98`（= `sp_cap+0x15C8`）：**builder 之外 0 写者**
  （0x89C0E0 内、builder 前/后 sp store 扫描均 0 命中）；
- `plan+0x930` 本身只在 `0x89C4B0 str w0,[sp,#0x930]` 被写（= ctx+4 返回值）；
- ⇒ `plan+0xC98` 的值完全由 builder 循环的 `w2` 决定 ⇒ **E2 单点有效**。

---

## 六、537 D2 / D10 逐条判定

| 537 条 | 537 的说法 | 本报告判定 | 证据 |
|---|---|---|---|
| D2-a | "断言 `ctx+0x30=[request+0]`，反汇编却是 sp 相对 ⇒ 若 ctx/request 不指向这些栈位置，因果假设不成立" | **误读**：sp 相对就是 ctx 相对；映射已精确给出（§1/§2）。断言成立 | ◆ |
| D2-b | "断言 '跳过分支清 ctx+0x37..0x45'，实际 `[sp,#0x18a/0x197..0x19d/0x18F]`" | **成立**（还漏 `ctx+0x32`；`0x89FD28` 的 stur 覆盖 `0x18F..0x196`=`ctx+0x37..0x3E`） | ◆ |
| D2-c | "断言 VdOut 构造器清 `request+0`，实际 `[sp,#0x50]/[sp,#0x20]`" | **成立 4/4**；x0=request 基址已逐条核对（ctor1 条件清，须记）；另外 `0x84C4F8/0x84E2F4` 的 `[sp,#0x70]` 也是 request+0（536 未列 ctor3/4 的基址） | ◆ |
| D10 | "E1 落到 eep 站后，是否真把标志传到构建者读取的栈位置，未静态闭环" | **成立且升级**：传递链是闭环的（指针原样传 builder x20），但中间插入 **`0x89B050` 清洗门**（§4.3）——E1 不保证 plan+0xC98=1；第二道门由 drive 描述符 `+0x8E` 决定 | ◆ 指令 / ◇ 语义 |
| 536 §10.2 | "constructors 清 request[0] ⇒ 恒跳过 ⇒ plan pas=0" | **不完整**：G1（request[0] 门）之外还有 G2（`0x89B050`）；且 `ctx+0x30` 在 `0x89F4D0` 还有第二清零点。E1 只需过 G1，**过不了 G2** | ◆/◇ |
| 536 §11.3 | "E1 已应用但无效" | **判据无效**（537 D1 已指出：事后读 pdobj/事件块/环，未读 plan/record 的 C98）；**静态结论应是"可能只部分生效或被 G2 清掉"，不能判 E1 无效** | ◇ |

**对 537 的修正建议**：
1. D2 不应作为"E1/E2 因果假设不成立"的依据——基址已闭环，E2 的因果较强；
2. D10 升级为"D2 级"：新增的第二道门 `0x89B050` 是 E1 失效的最可能静态解释；
3. 537 的"最小补丁点"应改写为"E2 单点（保证 plan pas=1）/ E1+NOP 0x89B068（语义完整）"，
   并先补"录制中读 record+0xC98"的观测（见 §8）。

---

## 七、最小正确补丁点（针对"plan+0xC98=1"）

先给出两道门的完整因果图（◆）：

```
[G0 路径]  dispatcher 0x89F2A0 被 0x8402F0 调用（视频 VdOut opcode 0x64..0x69）
  ├ G1: 0x89F834  cbz [ctx+0x30] → 0x89FD00 跳过分支：清 ctx+0x32、ctx+0x37..0x45
  │      （ctx+0x30 = request[0]，被 4 个构造器清 0；另有 0x89F4D0 二次清零）
  ├ 真分支：eep+0x188D8 bit13 → ctx+0x3C..0x3F=1 等
  ├ 指针原样传给 capture main 0x89C0E0
  ├ G2: 0x89B050 sanitize：desc[i]==0 ⇒ 清 ctx+0x3C+i（desc flag 来自 drive 描述符 +0x8E）
  └ builder 0x89BE60：ctx+0x3C..0x3F → plan+0xC98/CA4/CB0/CBC → thunk 0x8CB110 → Begin 0xD3B080
     → record+0xC98..（memcpy 0xD20）
```

| 候选 | site / 原→新 | 大小 | 效果 | 前提/风险 | 建议 |
|---|---|---|---|---|---|
| **P1（最小，单点）** | `0x89BFF0` `22144038`→`22008052`（`ldrb w2,[x1],#1`→`mov w2,#1`）**= E2** | 4 B | 循环 4 次全写 1 ⇒ **plan+0xC98=1**（CA4/CB0/CBC=1） | 位于 G1/G2 下游；只要求 builder 执行（G0）；丢失 per-slot 区分；`x1` 不再自增但循环用 `x0` 判终止（安全） | ★ 首个确定性补丁/正对照 |
| **P2（语义完整，2 点半）** | `0x89F834` `60260034`→`1f2003d5`（E1） **＋** `0x89B068` `7ff00039`→`1f2003d5`（NOP 清零点） | 8 B | eep 站恢复 per-slot（C98..CBC 来自 eep bit13..），且不再被 G2 清 | 需要原始 eep 语义；`0x89B078..` 对 ctx+0x40..0x43 的清仍生效 | 语义正确、推荐用于"为什么 60p 本应开"的论证 |
| P3（单 4B 绕 G2） | `0x89B050` `020080d2`→`c0035fd6`（`mov x2,#0`→`ret`） | 4 B | 整个 sanitize 跳过（含 +0x40..0x43 的条件清） | 影响两个调用点（视频 `0x89C438`＋still/AF `0x8ABEC8`），面更大 | 仅当 P2 受限时 |
| P4（上游真修） | drive 描述符表 `+0x8E` / drive id 选择路径（数据层） | — | 从模式/drive 配置层让 desc flag=1 | 需运行期 drive id 与表项语义确认（○） | 60p-only 的最终方向 |
| P0（观测，先做） | 录制中读 **record+0xC98**（Begin thunk `0x8CB110` 入口处 `x1`＝plan，采 plan+0xC98/CA4/CB0/CBC） | — | 区分"没生效 / 被 G2 清 / 到了 record 但下游丢" | 需要 hole 探针或服务模式录制中采样（537 已立 SOP） | ★ 与 P1 同轮做 |

**为什么"只说 E1/E2"不够**：E1 在 G1 上游、E2 在 G2 下游；真正的问题是
**G2（`0x89B050`）以及它的输入 drive 描述符 `+0x8E`**。若 P1 让 plan+0xC98=1 但 PD 事件仍无，
则断点已不在本层，而回到 534 §12 的 B1（`record+0x1C68` 描述符跨组件回填）——
此时 E1/E2 的争议可以彻底关闭。

---

## 八、S9 对照（◆ 同构，验证 ctx 结构识别正确）

- S9 派发器 = `0x8C85C0`（S5 `0x89F2A0` 的同构体；唯一调用者 `0x86CAA0`）；
  帧 `0x17B0`，ctx = `sp+0x160`（`0x8C85E0 mov x2,#0x1650; add x0,sp,#0x160; memset`），`x28=x0=request`。
- S9 门 = `0x8C8B98 ldrb w0,[sp,#0x1B0]; 0x8C8B9C cbz w0,0x8C9318`（ctx+0x50；S5 是 ctx+0x30，**S9 ctx 字段比 S5 整体 +0x20**）。
- S9 跳过分支 `0x8C9318..0x8C9340`：清 `ctx+0x52`、`ctx+0x57..0x65`
  （`0x8C9324..0x8C933C` 七个 strb ＋ `0x8C9340 stur d0,[sp,#0x1B7]`）——与 S5 的清零模式
  （{gate+2} ∪ gate+7..gate+0x15）**逐指令同构**，仅基址偏移 0x20。
- S9 真分支 `0x8C8BA0..`：`mov w0,#1; strb [sp+0x1B2]`（ctx+0x52=1）＋读 eep `+0x8D8` bit13 等
  （`0x8C8BB4 eor x1,x0,#0x80` 起同 S5 形态）。
⇒ **结构识别正确（S5/S9 同源代码形状互证）；两机差异在偏移，不在控制流。**
这也意味着：若 S9 60p 有 PD 而 S5 没有，差异更可能在 §4.4 的 **drive 描述符 `+0x8E`/drive id**
（S9 对应表未在本轮展开，○ 下一轮可做同构查表）。

---

## 九、未闭环事项（◆ 已知边界）

1. **G0**：60p 录制时 `0x89F2A0 → 0x89C0E0 → builder` 是否确实执行（静态可达性成立，
   但 `0x89C0E0` 内 `0x89C3DC cbnz w0,0x89C938` 等 5 个分支可能改走别的路径；○ 需 LR/计数探针，
   537 §五 的 hole 方案正好可回答）；
2. **G2 输入**：60p 所用 drive id（`drive_info+0x1C` → 映射表 → 描述符）及描述符 `+0x8E` 实际值
   （表已解出，24 项中仅 {1,12,13,23} 为 1；○ 需运行期读 `ctx+0x1B0` 指针→`+0x8E`）；
3. 尺寸门 `0x7F2960..0x7F299C`（宽/高 ≤0x3F 时清 desc）对视频尺寸是否生效（○）；
4. `ctx+0x45` 的消费者未找到（builder 不读；○）；
5. `request[0]` 的语义（flag 名）未定：4 个构造器只写 0；派发器 `0x89F3DC`/`0x89F428`
   两处读它决定 init 路径；ctor1 `w20==0` 分支下 request[0] 无写者（○ 运行期可能为脏/继承）；
6. `0x89C0E0` 的 aux 块 `sp+0x108` 与 `[sp+0xf0]`（builder x1）内容 ○；
7. 本报告全部结论**离线静态**；与 536 上机结果的对照必须用"录制中读 record+0xC98"补齐（§7 P0）。

---

## 十、可复跑命令（只读、离线）

```bash
cd <workspace>
P=.venv-mac/bin/python
# 派发器入口/帧
$P work/s9port/open/d9.py dis s5 0x89F2A0 120
# ctx+0x30 门与跳过分支
$P work/s9port/open/d9.py dis s5 0x89F4A0 40
$P work/s9port/open/d9.py dis s5 0x89F7E0 80
$P work/s9port/open/d9.py dis s5 0x89FCE0 100
# builder 与调用点
$P work/s9port/open/d9.py dis s5 0x89BE60 100
$P work/s9port/open/d9.py dis s5 0x89C4C0 60
# 第二道门
$P work/s9port/open/d9.py dis s5 0x89B050 40
$P work/s9port/open/d9.py dis s5 0x89C32C 70
# 4 个构造器
$P work/s9port/open/d9.py dis s5 0x4EBE40 40
$P work/s9port/open/d9.py dis s5 0x4EC1A0 40
$P work/s9port/open/d9.py dis s5 0x84C4A0 40
$P work/s9port/open/d9.py dis s5 0x84E2A0 40
# 描述符表（读字节）
$P - <<'EOF'
import struct
d=open('work/compress_pr_app.bin','rb').read(); base=0x11CA36000
tb=0x11EAFA320
for i in range(0x18):
    key,pad,p=struct.unpack_from('<IIQ',d,tb-base+i*0x10)
    print(i, hex(key), hex(p), d[p-base+0x8a:p-base+0x8f].hex())
EOF
```
（本轮临时分析辅助 `/tmp/an.py`：`dis/end/wr/sp/reg/refs` 子命令，基于 capstone 5.0.7；
如需入库，可放 `work/s9port/open/`。）
